$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
& node (Join-Path $PSScriptRoot 'init-local.cjs')
if ($LASTEXITCODE -ne 0) { throw 'Local environment initialization failed.' }
& docker compose --project-directory $root --env-file (Join-Path $root '.env') -f (Join-Path $root 'docker-compose.yml') up --build -d
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose startup failed.' }
Write-Host "Local development gateway: http://localhost:8080"
Write-Host "Credentials: $(Join-Path $root '.env') (keep private)"
