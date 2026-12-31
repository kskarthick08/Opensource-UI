$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw 'No local .env found; nothing stopped.'
}
& docker compose --project-directory $root --env-file $envFile -f (Join-Path $root 'docker-compose.yml') stop
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose shutdown failed.' }
Write-Host 'Services stopped. Containers and the PostgreSQL volume were preserved.'
