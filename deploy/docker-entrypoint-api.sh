#!/bin/sh
set -eu

echo "[entrypoint] bootstrap: wait deps -> migrate -> seed"
python -m app.bootstrap

echo "[entrypoint] starting uvicorn"
# One event loop per worker: broadcast fan-out is CPU-bound in Python, so a
# container with several cores can scale horizontally with API_WORKERS (each
# worker subscribes to Redis and owns its own WebSocket connections).
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --workers "${API_WORKERS:-1}" \
  --ws-max-size "${WS_MAX_SIZE:-65536}" \
  --no-access-log \
  --proxy-headers \
  --forwarded-allow-ips='*'
