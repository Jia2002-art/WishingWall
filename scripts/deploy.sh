#!/bin/sh
# WishingWall one-command deployment.
#
#   sh scripts/deploy.sh                 # build images, start the stack, wait until healthy
#   sh scripts/deploy.sh --no-build      # reuse existing images
#   sh scripts/deploy.sh --port 9000     # change host port (also fixes WEB_ORIGIN)
#   sh scripts/deploy.sh --scale 2       # run 2 api replicas
#   sh scripts/deploy.sh --workers 4     # uvicorn workers per api container
#
# Requirements: Docker Engine / Docker Desktop with Docker Compose v2 ("docker compose").
# The script creates .env from .env.example on first run and never prints secrets.
set -eu
cd "$(dirname "$0")/.."

SCALE=1
BUILD=1
PORT=""
WORKERS=""
PORT_CHANGED=0

usage() {
  sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
}

die() {
  echo "deploy failed: $*" >&2
  exit 1
}

while [ $# -gt 0 ]; do
  case "$1" in
    --no-build) BUILD=0 ;;
    --scale)
      [ $# -ge 2 ] || die "--scale requires a value"
      SCALE="$2"; shift ;;
    --scale=*) SCALE="${1#*=}" ;;
    --workers)
      [ $# -ge 2 ] || die "--workers requires a value"
      WORKERS="$2"; shift ;;
    --workers=*) WORKERS="${1#*=}" ;;
    --port)
      [ $# -ge 2 ] || die "--port requires a value"
      PORT="$2"; shift ;;
    --port=*) PORT="${1#*=}" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

for pair in "scale:$SCALE" "port:$PORT" "workers:$WORKERS"; do
  name="${pair%%:*}"
  val="${pair#*:}"
  if [ -n "$val" ]; then
    case "$val" in
      *[!0-9]*) die "--$name must be a positive integer (got '$val')" ;;
      0) die "--$name must be a positive integer (got 0)" ;;
    esac
  fi
done

# --- preflight ---------------------------------------------------------------
command -v docker >/dev/null 2>&1 || die "docker not found. Install Docker Engine / Docker Desktop first."
docker info >/dev/null 2>&1 || die "Docker daemon is not reachable. Start Docker Desktop / dockerd and retry."
docker compose version >/dev/null 2>&1 || die "'docker compose' (Compose v2) not available. Upgrade Docker."
command -v curl >/dev/null 2>&1 || die "curl not found (required to wait for the health endpoint)."

# --- .env --------------------------------------------------------------------
if [ ! -f .env ]; then
  cp .env.example .env
  echo "[deploy] created .env from .env.example (defaults are ready for a local demo)"
fi

# Read a KEY=VALUE line from .env (last occurrence wins, no shell evaluation).
env_get() {
  awk -F= -v k="$1" '$1 == k { sub(/^[^=]*=/, ""); sub(/\r$/, ""); v = $0 } END { print v }' .env
}

# Replace KEY=VALUE in .env (append when missing), keeping other lines intact.
env_set() {
  k="$1"; v="$2"; found=0; tmp=".env.tmp.$$"
  : > "$tmp"
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$(printf '\r')}"
    case "$line" in
      "$k"=*) printf '%s=%s\n' "$k" "$v" >> "$tmp"; found=1 ;;
      *) printf '%s\n' "$line" >> "$tmp" ;;
    esac
  done < .env
  [ "$found" = 1 ] || printf '%s=%s\n' "$k" "$v" >> "$tmp"
  mv "$tmp" .env
}

OLD_PORT="$(env_get WEB_PORT)"
[ -n "$OLD_PORT" ] || OLD_PORT=8088

if [ -n "$PORT" ]; then
  env_set WEB_PORT "$PORT"
  PORT_CHANGED=1
fi
if [ -n "$WORKERS" ]; then
  env_set API_WORKERS "$WORKERS"
fi

WEB_PORT_FINAL="$(env_get WEB_PORT)"
[ -n "$WEB_PORT_FINAL" ] || WEB_PORT_FINAL=8088
ORIGIN="$(env_get WEB_ORIGIN)"

# When the port changes and WEB_ORIGIN still points at the default localhost
# origin, keep them in sync (otherwise the API rejects the browser's WS Origin).
if [ "$PORT_CHANGED" = 1 ] && [ "$PORT" != "$OLD_PORT" ]; then
  case "$ORIGIN" in
    ""|"http://localhost:$OLD_PORT"|"http://127.0.0.1:$OLD_PORT"|"http://localhost:$OLD_PORT/")
      env_set WEB_ORIGIN "http://localhost:$PORT"
      ORIGIN="http://localhost:$PORT"
      echo "[deploy] WEB_ORIGIN updated to http://localhost:$PORT (keep it in sync with WEB_PORT)"
      ;;
  esac
fi
[ -n "$ORIGIN" ] || ORIGIN="http://localhost:$WEB_PORT_FINAL"

# --- start -------------------------------------------------------------------
echo "[deploy] starting WishingWall (api replicas=$SCALE, port=$WEB_PORT_FINAL, build=$BUILD) ..."
if [ "$BUILD" = 1 ]; then
  docker compose up -d --build --scale "api=$SCALE"
else
  docker compose up -d --scale "api=$SCALE"
fi

# --- wait until the public entry reports a healthy backend -------------------
URL="http://localhost:$WEB_PORT_FINAL"
echo "[deploy] waiting for $URL/api/health ..."
i=0
HEALTHY=0
while [ "$i" -lt 90 ]; do
  if curl -fsS --max-time 3 "$URL/api/health" 2>/dev/null | grep -q '"status":"ok"'; then
    HEALTHY=1
    break
  fi
  i=$((i + 1))
  sleep 2
done

if [ "$HEALTHY" != 1 ]; then
  echo "[deploy] service did not become healthy in time; recent status/logs:" >&2
  docker compose ps >&2 || true
  docker compose logs --tail 60 api >&2 || true
  die "health check timed out"
fi

echo "[deploy] done."
echo "  URL      : $URL"
echo "  Health   : $URL/api/health"
echo "  Demo     : zhaoxin / cuixiaolin / wuchangshuo / dongqichang / wangmeili / liu / z_demo / c_demo"
echo "  Password : demo123456 (demo data is seeded on first start; reset with: sh scripts/reset_demo.sh)"
echo "  Verify   : sh scripts/smoke.sh"
echo "  Docs     : docs/DEPLOY.md (deployment) | docs/OPERATIONS.md (operations & capacity)"
echo "  Stop     : docker compose down        (keeps volumes/data)"
echo "  Wipe     : docker compose down -v     (deletes MySQL/Redis/avatar volumes)"
