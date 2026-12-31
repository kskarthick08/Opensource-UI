#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -f "$root/.env" ]]; then
  printf 'No local .env found; nothing stopped.\n' >&2
  exit 1
fi
docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/docker-compose.yml" stop
printf 'Services stopped. Containers and the PostgreSQL volume were preserved.\n'
