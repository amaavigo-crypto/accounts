#!/usr/bin/env bash
# Build and run this folder's copy in Docker. Run as the normal server user (not with sudo).
#   live:    ENABLE_JOBS=true bash deploy/docker-deploy.sh                        (port 8080)
#   staging: APP_NAME=accounts-staging HOST_PORT=8081 bash deploy/docker-deploy.sh (no scheduler)
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f backend/.env ] || { echo "No backend/.env in $(pwd)" >&2; exit 1; }
[ "$(id -u)" != "0" ] || { echo "Run as the normal user, not root." >&2; exit 1; }

export APP_NAME="${APP_NAME:-accounts}"
export HOST_PORT="${HOST_PORT:-8080}"
export APP_TAG="$(git rev-parse --short HEAD)"
[ "${ENABLE_JOBS:-false}" = "true" ] && export COMPOSE_PROFILES=jobs

# /dev/null stops Compose from re-reading .env files with its own rules ($ signs).
dc() { docker compose --env-file /dev/null -f docker-compose.server.yml "$@"; }

healthy() {
  for _ in $(seq 1 40); do
    curl -fsS --max-time 5 "http://127.0.0.1:${HOST_PORT}/health/db" 2>/dev/null | grep -q '"status":"connected"' && return 0
    sleep 3
  done
  return 1
}

running="$(dc ps -q api)"
prev=""
[ -z "$running" ] || prev="$(docker inspect --format '{{.Config.Image}}' "$running" | sed 's/.*://')"

dc build
if dc up -d --no-build --remove-orphans && healthy; then
  echo "OK: ${APP_NAME} ${APP_TAG} on port ${HOST_PORT}"
  docker image prune -f >/dev/null 2>&1 || true
  exit 0
fi

echo "FAILED. Last logs:" >&2
dc logs --tail 50 api >&2 || true
if [ -n "$prev" ] && [ "$prev" != "$APP_TAG" ]; then
  echo "Rolling back to ${prev}" >&2
  APP_TAG="$prev" dc up -d --no-build
fi
exit 1
