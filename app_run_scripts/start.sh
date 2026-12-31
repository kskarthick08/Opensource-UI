#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

for command in docker node curl; do
  if ! command -v "$command" >/dev/null 2>&1; then
    printf '%s is required. Install it before starting the local stack.\n' "$command" >&2
    exit 1
  fi
done
if ! docker compose version >/dev/null 2>&1; then
  echo 'Docker Compose v2 is required.' >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo 'Docker is unavailable. Start Docker Desktop or the Docker engine.' >&2
  exit 1
fi

node "$root/app_run_scripts/init-local.cjs"
echo 'Building and starting the development stack; the backend applies its draft schema on startup.'
docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/docker-compose.yml" up --build -d --wait --wait-timeout 180

for url in http://localhost:8080/ http://localhost:8080/api/health; do
  if ! curl --fail --silent --show-error --max-time 5 "$url" >/dev/null; then
    printf 'Gateway check failed for %s. Check docker compose logs.\n' "$url" >&2
    exit 1
  fi
done
printf 'Application ready at http://localhost:8080\nDevelopment mail inbox: http://localhost:8025\nCredentials: %s/.env (keep private)\n' "$root"
