#!/bin/sh
set -eu

echo "[entrypoint] bootstrap: wait deps -> migrate -> seed"
python -m app.bootstrap

echo "[entrypoint] starting uvicorn"
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --no-access-log \
  --proxy-headers \
  --forwarded-allow-ips='*'
