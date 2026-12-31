# Windows host development: PostgreSQL and Mailpit in an isolated Compose project.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
$composeFile = Join-Path $root 'docker-compose.local.yml'
$stateFile = Join-Path $root '.local-run\processes.json'
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
$vite = Join-Path $root 'frontend\node_modules\vite\bin\vite.js'
$processes = [System.Collections.Generic.List[object]]::new()

foreach ($name in @('docker.exe', 'node.exe', 'powershell.exe')) {
    if (-not (Get-Command $name -CommandType Application -ErrorAction SilentlyContinue)) {
        throw "$name is required."
    }
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Backend virtual environment not found. Set it up with an organization-approved Python runtime and uv sync --project backend --locked.'
}
if (-not (Test-Path -LiteralPath $vite -PathType Leaf)) {
    throw 'Frontend dependencies not found. Install them with npm ci --prefix frontend.'
}
try {
    & $python -c "import uvicorn, psycopg, pydantic_settings"
    if ($LASTEXITCODE -ne 0) { throw "Python exited with code $LASTEXITCODE." }
} catch {
    throw "The backend Python environment cannot run or is missing dependencies. Use an organization-approved runtime. $_"
}
if (Test-Path -LiteralPath $stateFile) {
    throw 'Local process tracking exists. Close the local server windows and run stop-local.ps1 first.'
}
foreach ($port in @(8000, 8080, 15432, 11025, 18025, 24678)) {
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $_.LocalPort -eq $port })
    if ($listeners.Count -gt 0) {
        $owners = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
        throw "TCP port $port is already in use (process IDs: $owners). No process was terminated."
    }
}
& docker compose version | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose v2 is required.' }
& docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker is unavailable. Start Docker Desktop or the Docker engine.' }

& node (Join-Path $root 'app_run_scripts\init-local.cjs')
if ($LASTEXITCODE -ne 0) { throw 'Local environment initialization failed.' }

function Read-LocalValue([string] $name) {
    $lines = @(Get-Content -LiteralPath $envFile | Where-Object { $_ -match "^$name=" })
    if ($lines.Count -ne 1) { throw "Expected exactly one $name entry in .env." }
    $value = $lines[0].Substring($name.Length + 1)
    if ($value -notmatch '^[A-Za-z0-9_]+$') {
        throw "$name must be an unquoted alphanumeric or underscore value for host development."
    }
    return $value
}

$dbName = Read-LocalValue 'POSTGRES_DB'
$dbUser = Read-LocalValue 'POSTGRES_USER'
$dbPassword = Read-LocalValue 'POSTGRES_PASSWORD'
$environmentNames = @(
    'POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'DATABASE_URL', 'ENVIRONMENT',
    'PUBLIC_ORIGIN', 'COOKIE_SECURE', 'DEV_SKIP_MFA', 'BOOTSTRAP_DEV_USERS',
    'SMTP_HOST', 'SMTP_PORT', 'SMTP_FROM', 'SMTP_STARTTLS', 'DEV_API_PROXY_TARGET',
    'OPENSOURCE_UI_LOCAL_ROOT'
)
$originalEnvironment = @{}
foreach ($name in $environmentNames) {
    $originalEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
$env:POSTGRES_DB = $dbName
$env:POSTGRES_USER = $dbUser
$env:POSTGRES_PASSWORD = $dbPassword
$env:DATABASE_URL = "postgresql://${dbUser}:${dbPassword}@127.0.0.1:15432/$dbName"
$env:ENVIRONMENT = 'development'
$env:PUBLIC_ORIGIN = 'http://localhost:8080'
$env:COOKIE_SECURE = 'false'
$env:DEV_SKIP_MFA = 'true'
$env:BOOTSTRAP_DEV_USERS = 'true'
$env:SMTP_HOST = '127.0.0.1'
$env:SMTP_PORT = '11025'
$env:SMTP_FROM = 'no-reply@example.com'
$env:SMTP_STARTTLS = 'false'
$env:DEV_API_PROXY_TARGET = 'http://127.0.0.1:8000'
$env:OPENSOURCE_UI_LOCAL_ROOT = $root

function Start-LocalWindow([string] $script) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $process = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-NoExit', '-EncodedCommand', $encoded) -WorkingDirectory $root -PassThru
    $processes.Add([pscustomobject]@{
        pid = $process.Id
        startTimeUtcTicks = $process.StartTime.ToUniversalTime().Ticks
        encodedCommand = $encoded
    })
    New-Item -ItemType Directory -Path (Split-Path -Parent $stateFile) -Force | Out-Null
    [pscustomobject]@{ version = 1; processes = @($processes.ToArray()) } |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $stateFile -Encoding UTF8
}

function Wait-ForHttp([string] $url, [int] $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        try {
            $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
            if ($response.StatusCode -eq 200) { return }
        } catch {}
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for $url. Check the local server windows. Close them and run stop-local.ps1 before retrying."
}

Write-Host 'Starting isolated host-development PostgreSQL and Mailpit...'
& docker compose --project-name opensource-ui-local --project-directory $root --env-file $envFile -f $composeFile up -d --wait --wait-timeout 120
if ($LASTEXITCODE -ne 0) { throw 'Host infrastructure startup failed. Check Compose logs.' }

Write-Host 'Starting the backend; its draft schema is applied at startup.'
Start-LocalWindow @'
Set-Location -LiteralPath $env:OPENSOURCE_UI_LOCAL_ROOT
& (Join-Path $env:OPENSOURCE_UI_LOCAL_ROOT 'backend\.venv\Scripts\python.exe') -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload --reload-dir backend/app
'@
Wait-ForHttp 'http://127.0.0.1:8000/api/health' 60

Write-Host 'Starting the frontend...'
Start-LocalWindow @'
Set-Location -LiteralPath (Join-Path $env:OPENSOURCE_UI_LOCAL_ROOT 'frontend')
& node (Join-Path $env:OPENSOURCE_UI_LOCAL_ROOT 'frontend\node_modules\vite\bin\vite.js') --host 127.0.0.1 --port 8080 --strictPort
'@
Wait-ForHttp 'http://localhost:8080/' 60
Wait-ForHttp 'http://localhost:8080/api/health' 30
Write-Host 'Application ready at http://localhost:8080; mail inbox: http://localhost:18025'
Write-Host 'Close the local server windows, then run app_run_scripts\stop-local.ps1. The database volume is preserved.'
} finally {
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $originalEnvironment[$name], 'Process')
    }
}
