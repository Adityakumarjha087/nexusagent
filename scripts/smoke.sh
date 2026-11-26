#!/usr/bin/env bash
# Scripted end-to-end sample of every major NexusAgent feature against the running compose stack.
# Usage: docker compose up -d --build --wait && ./scripts/smoke.sh
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose ps --status running --services | grep -q '^backend$' || {
  echo "backend is not running; start the stack with: docker compose up -d --build --wait" >&2
  exit 1
}
docker compose exec -T -e API_URL=http://localhost:8000 backend python - < scripts/smoke.py
