#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
# Restore the initial demo data (8 accounts + 10 cards) and clear sessions.
# With --scale api=2, stop extra instances first or run against a specific one.
docker compose exec -T api python -m app.seed --reset
