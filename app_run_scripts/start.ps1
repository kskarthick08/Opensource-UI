$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
$composeFile = Join-Path $root 'docker-compose.yml'

foreach ($command in @('docker', 'node')) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        throw "$command is required. Install it before starting the local stack."
    }
}
& docker compose version | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose v2 is required.' }
& docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker is unavailable. Start Docker Desktop or the Docker engine.' }

& node (Join-Path $PSScriptRoot 'init-local.cjs')
if ($LASTEXITCODE -ne 0) { throw 'Local environment initialization failed.' }

Write-Host 'Building and starting the development stack; the backend applies its draft schema on startup.'
& docker compose --project-directory $root --env-file $envFile -f $composeFile up --build -d --wait --wait-timeout 180
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose startup failed. Check docker compose logs.' }

foreach ($url in @('http://localhost:8080/', 'http://localhost:8080/api/health')) {
    try {
        $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
        if ($response.StatusCode -ne 200) { throw "Unexpected HTTP status $($response.StatusCode)" }
    } catch {
        throw "Gateway check failed for $url. Check docker compose logs. $_"
    }
}
Write-Host 'Application ready at http://localhost:8080'
Write-Host 'Development mail inbox: http://localhost:8025'
Write-Host "Credentials: $envFile (keep private)"
