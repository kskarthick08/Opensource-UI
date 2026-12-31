#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
node "$root/app_run_scripts/init-local.cjs"
docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/docker-compose.yml" up --build -d
printf 'Local development gateway: http://localhost:8080\nCredentials: %s/.env (keep private)\n' "$root"
