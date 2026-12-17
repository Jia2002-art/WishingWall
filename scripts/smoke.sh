#!/bin/sh
# Post-deploy smoke test (read-only against a running WishingWall stack).
#
#   sh scripts/smoke.sh                       # target http://localhost:${WEB_PORT:-8088}
#   sh scripts/smoke.sh http://host:port      # custom entry URL
#
# Checks the public Nginx entry: static page + security headers, /healthz,
# /api/health dependencies, anonymous read of /api/cards, 401 on /api/auth/me,
# and a real WebSocket upgrade handshake through /ws.
# Requires the stack to be running from this directory (uses `docker compose exec`
# for the WebSocket handshake when no host python3 is available).
set -eu
cd "$(dirname "$0")/.."

env_get() {
  [ -f .env ] || { echo ""; return; }
  awk -F= -v k="$1" '$1 == k { sub(/^[^=]*=/, ""); sub(/\r$/, ""); v = $0 } END { print v }' .env
}

WEB_PORT_VAL="$(env_get WEB_PORT)"
[ -n "$WEB_PORT_VAL" ] || WEB_PORT_VAL=8088
BASE="${1:-http://localhost:$WEB_PORT_VAL}"
BASE="${BASE%/}"
ORIGIN="$(env_get WEB_ORIGIN)"
[ -n "$ORIGIN" ] || ORIGIN="$BASE"

command -v curl >/dev/null 2>&1 || { echo "smoke failed: curl not found" >&2; exit 1; }

PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  PASS  $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "  FAIL  $1" >&2; }

# GET body (no -f, so 4xx bodies are still readable); prints nothing on transport error.
get()  { curl -sS --max-time 5 "$1" 2>/dev/null || true; }
code() { curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null || true; }

echo "== smoke: $BASE (Origin: $ORIGIN) =="

# 1. Nginx health endpoint
BODY="$(get "$BASE/healthz")"
[ "$BODY" = "ok" ] && ok "nginx /healthz -> ok" || bad "nginx /healthz (got: $BODY)"

# 2. API health + dependencies
BODY="$(get "$BASE/api/health")"
if echo "$BODY" | grep -q '"status":"ok"' && echo "$BODY" | grep -q '"mysql":{"ok":true' && echo "$BODY" | grep -q '"redis":{"ok":true'; then
  ok "api /api/health -> ok (mysql + redis up)"
else
  bad "api /api/health (got: $BODY)"
fi

# 3. SPA shell
BODY="$(get "$BASE/")"
if echo "$BODY" | grep -q '<div id="app">' && echo "$BODY" | grep -qi '<!doctype html>'; then
  ok "frontend / serves the SPA shell"
else
  bad "frontend / did not return the built index.html"
fi

# 4. Anonymous cards snapshot
BODY="$(get "$BASE/api/cards")"
if echo "$BODY" | grep -q '"cards":\[' && echo "$BODY" | grep -q '"total":'; then
  TOTAL="$(echo "$BODY" | sed -n 's/.*"total":\([0-9][0-9]*\).*/\1/p')"
  ok "api GET /api/cards -> snapshot (total=${TOTAL:-?})"
else
  bad "api GET /api/cards (got: $(echo "$BODY" | cut -c1-120))"
fi

# 5. Unauthenticated /api/auth/me must be 401 with the unified error shape
BODY="$(get "$BASE/api/auth/me")"
C="$(code "$BASE/api/auth/me")"
if [ "$C" = "401" ] && echo "$BODY" | grep -q '"code":"UNAUTHENTICATED"'; then
  ok "api GET /api/auth/me -> 401 UNAUTHENTICATED"
else
  bad "api GET /api/auth/me expected 401 UNAUTHENTICATED (http=$C body=$(echo "$BODY" | cut -c1-120))"
fi

# 6. Security headers on the web entry
HDR="$(curl -sS --max-time 5 -D - -o /dev/null "$BASE/" 2>/dev/null || true)"
MISSING=""
for h in "x-content-type-options: nosniff" "x-frame-options: deny" "content-security-policy:" "referrer-policy:"; do
  echo "$HDR" | tr 'A-Z' 'a-z' | grep -q "$h" || MISSING="$MISSING ${h%%:*}"
done
[ -z "$MISSING" ] && ok "security headers present (nosniff / frame-options / CSP / referrer)" || bad "missing security headers:$MISSING"

# 7. WebSocket upgrade handshake through Nginx -> api
WS_RESULT=""
if command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1; then
  PYBIN="$(command -v python3 >/dev/null 2>&1 && echo python3 || echo python)"
  WS_RESULT="$("$PYBIN" - "$BASE" "$ORIGIN" <<'PY' 2>/dev/null || true
import base64, os, socket, sys
from urllib.parse import urlparse
base, origin = sys.argv[1], sys.argv[2]
u = urlparse(base)
host, port = u.hostname or "localhost", u.port or (443 if u.scheme == "https" else 80)
key = base64.b64encode(os.urandom(16)).decode()
req = (
    "GET /ws HTTP/1.1\r\n"
    f"Host: {host}:{port}\r\n"
    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
    f"Origin: {origin}\r\n\r\n"
)
try:
    s = socket.create_connection((host, port), timeout=5)
    s.sendall(req.encode())
    data = s.recv(512)
    s.close()
    print("101" if data.startswith(b"HTTP/1.1 101") else data.split(b"\r\n", 1)[0].decode("latin1"))
except Exception as exc:  # noqa: BLE001
    print(f"error: {exc}")
PY
)"
fi
if [ -z "$WS_RESULT" ] || echo "$WS_RESULT" | grep -q '^error:'; then
  # No usable host Python (e.g. Windows without python on PATH): use the api
  # container's interpreter, connecting to the nginx service over the compose net.
  WS_RESULT="$(docker compose exec -T -e SMOKE_ORIGIN="$ORIGIN" api python - <<'PY' 2>/dev/null || true
import base64, os, socket
origin = os.environ["SMOKE_ORIGIN"]
key = base64.b64encode(os.urandom(16)).decode()
req = (
    "GET /ws HTTP/1.1\r\nHost: localhost\r\n"
    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
    f"Origin: {origin}\r\n\r\n"
)
try:
    s = socket.create_connection(("nginx", 80), timeout=5)
    s.sendall(req.encode())
    data = s.recv(512)
    s.close()
    print("101" if data.startswith(b"HTTP/1.1 101") else data.split(b"\r\n", 1)[0].decode("latin1"))
except Exception as exc:  # noqa: BLE001
    print(f"error: {exc}")
PY
)"
fi
if [ "$WS_RESULT" = "101" ]; then
  ok "ws /ws upgrade handshake -> 101 Switching Protocols"
else
  bad "ws /ws handshake (got: ${WS_RESULT:-no response}; check WEB_ORIGIN=$ORIGIN matches the access URL)"
fi

echo "== smoke result: $PASS passed, $FAIL failed =="
[ "$FAIL" -eq 0 ]
