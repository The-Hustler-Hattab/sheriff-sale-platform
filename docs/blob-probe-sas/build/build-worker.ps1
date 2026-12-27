# Run with PowerShell 7+ from the repository root. The default only stages source.
[CmdletBinding()]
param([switch]$Build, [string]$Platform = 'linux/amd64')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($Platform -notin @('linux/amd64','linux/arm64')) { throw 'Unsupported Linux worker platform' }

$root = (Get-Location).Path
if (!(Test-Path -LiteralPath 'Dockerfile.dockerignore')) { throw 'Run from the repository root' }
$stage = New-Item -ItemType Directory -Force (Join-Path $root ('.scratch/worker-build-' + [guid]::NewGuid()))
$context = New-Item -ItemType Directory (Join-Path $stage 'context')
$revision = git rev-parse --verify HEAD
if ($LASTEXITCODE) { throw 'Cannot identify source revision' }
$source = git -c core.quotepath=false ls-files -co --exclude-standard -- src
if ($LASTEXITCODE -or !$source) { throw 'Cannot enumerate source files' }
$files = [string[]](@('Dockerfile','Dockerfile.dockerignore','pyproject.toml','uv.lock','alembic.ini') + $source)
[Array]::Sort($files, [StringComparer]::Ordinal)
$manifest = foreach ($file in $files) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { continue } # tracked working-tree deletion
    $dest = Join-Path $context $file
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest)) | Out-Null
    [IO.File]::Copy((Join-Path $root $file), $dest)
    $hash = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $file"
}
$manifestPath = Join-Path $stage 'inputs.sha256'
[IO.File]::WriteAllText($manifestPath, (($manifest -join "`n") + "`n"))
$fingerprint = (Get-FileHash $manifestPath).Hash.ToLowerInvariant()
$tag = "sheriff-sale-ingestion:src-$fingerprint"
Write-Output "Base revision $revision" "Build-input SHA256 $fingerprint" "Evidence $stage" "Local tag $tag"
if (!$Build) { return }

# Only run on an egress-isolated engine. RUN networking does not control registry resolution.
$socket = if ($IsWindows) { 'npipe:////./pipe/dockerDesktopLinuxEngine' } else { 'unix:///var/run/docker.sock' }
$config = New-Item -ItemType Directory (Join-Path $stage 'empty-docker-config')
$cli = @('--config', $config.FullName, '--host', $socket)
foreach ($ref in 'ghcr.io/astral-sh/uv:0.13.14','python:3.12-slim-bookworm') {
    $info = docker @cli image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}} {{json .RepoDigests}}' $ref
    if ($LASTEXITCODE -or !$info -or !$info.StartsWith("$Platform ")) { throw "Local base unavailable for $Platform ($ref)" }
    "$ref $info" | Add-Content (Join-Path $stage 'bases.txt')
}
docker @cli buildx build --builder default --load --pull=false --network=none --platform $Platform --tag $tag --label "org.opencontainers.image.revision=$revision" --label "org.sheriff-sale.build-inputs.sha256=$fingerprint" $context.FullName
if ($LASTEXITCODE) { throw 'Build failed. Review the offline cache before retrying.' }
$id = docker @cli image inspect --format '{{.Id}}' $tag
if ($LASTEXITCODE -or $id -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Missing local image ID' }
"$id $tag $Platform" | Set-Content (Join-Path $stage 'built-image.txt')
Write-Output "Built local image $id"
