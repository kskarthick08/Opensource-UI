$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw 'No local .env found; nothing stopped.'
}
& docker compose --project-directory $root --env-file $envFile -f (Join-Path $root 'docker-compose.yml') down
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose shutdown failed.' }
Write-Host 'Containers stopped. PostgreSQL volume was preserved.'
