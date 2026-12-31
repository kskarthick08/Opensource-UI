# Close the host-development server windows before running this script.
param([switch] $KeepInfrastructure)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$stateFile = Join-Path $root '.local-run\processes.json'
$envFile = Join-Path $root '.env'
$composeFile = Join-Path $root 'docker-compose.local.yml'

if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
    $state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    if ($state.version -ne 1 -or $null -eq $state.processes) {
        throw 'Invalid process tracking file; nothing was stopped.'
    }
    foreach ($entry in @($state.processes)) {
        $processId = 0
        if (-not [int]::TryParse([string]$entry.pid, [ref]$processId) -or $processId -le 0 -or
            [string]::IsNullOrWhiteSpace([string]$entry.startTimeUtcTicks) -or
            [string]::IsNullOrWhiteSpace([string]$entry.encodedCommand)) {
            throw 'Invalid process record; nothing was stopped.'
        }
        $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
        if ($process) {
            throw "Process $processId is still running or its ID has been reused. Close the host-development windows and verify the process before retrying; no process was terminated."
        }
    }
    foreach ($port in @(8000, 8080)) {
        $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $_.LocalPort -eq $port })
        if ($listeners.Count -gt 0) {
            throw "Port $port still has a listener. Verify that the host-development servers have exited before retrying; nothing was stopped."
        }
    }
}

if (-not $KeepInfrastructure) {
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
        throw 'No local .env found; infrastructure was not stopped.'
    }
    & docker compose --project-name opensource-ui-local --project-directory $root --env-file $envFile -f $composeFile stop
    if ($LASTEXITCODE -ne 0) { throw 'Host infrastructure shutdown failed; process tracking was preserved.' }
} else {
    Write-Host 'Host-development PostgreSQL and Mailpit were left running.'
}
if (Test-Path -LiteralPath $stateFile -PathType Leaf) {
    Remove-Item -LiteralPath $stateFile
}
Write-Host 'Host-development shutdown complete; its database volume was preserved.'
