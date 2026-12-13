#!/usr/bin/env bash
# Pull the latest code from GitHub and restart with zero data loss.
#   bash scripts/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build
docker image prune -f >/dev/null
docker compose -f docker-compose.prod.yml --env-file deploy/.env ps
