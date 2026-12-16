#!/bin/sh
# One-command regression for the whole stack: backend pytest (unit + integration,
# inside the api container) and frontend vitest + production build.
# Requires the compose stack to be running (`docker compose up -d`) and
# frontend dependencies installed (`cd frontend && npm ci`).
set -eu
cd "$(dirname "$0")/.."

echo "== backend: pytest (RUN_INTEGRATION=1) =="
docker compose exec -T -e RUN_INTEGRATION=1 api pytest -q

echo "== frontend: vitest =="
(cd frontend && npm test)

echo "== frontend: type-check + build =="
(cd frontend && npm run build)

echo "verify ok"
