#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

# Restore MySQL from a logical backup produced by scripts/backup.sh.
# Usage: scripts/restore.sh [path/to/wishingwall-YYYYmmdd-HHMMSS.sql.gz]
#        (defaults to the newest archive in $BACKUP_DIR, default ./backups)
# Redis only holds volatile state (sessions, presence, seq, op dedupe, rate
# limits) so it is flushed; API instances are restarted to drop old sockets.
BACKUP_DIR="${BACKUP_DIR:-./backups}"
FILE="${1:-}"

if [ -z "$FILE" ]; then
  FILE="$(ls -1t "$BACKUP_DIR"/wishingwall-*.sql.gz 2>/dev/null | head -n 1 || true)"
fi
if [ -z "$FILE" ] || [ ! -f "$FILE" ]; then
  echo "restore failed: no backup file found (looked in $BACKUP_DIR)" >&2
  exit 1
fi
if ! gzip -t "$FILE" 2>/dev/null; then
  echo "restore failed: $FILE is not a valid gzip archive" >&2
  exit 1
fi

echo "restoring $FILE ..."

# Recreate a clean schema so objects that were added after the dump disappear.
docker compose exec -T mysql sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -e "DROP DATABASE IF EXISTS \`$MYSQL_DATABASE\`; CREATE DATABASE \`$MYSQL_DATABASE\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"'

gzip -dc "$FILE" | docker compose exec -T mysql sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot --default-character-set=utf8mb4 "$MYSQL_DATABASE"'

# Volatile shared state: sessions, presence, seq/epoch, op idempotency, limits.
docker compose exec -T redis redis-cli FLUSHDB >/dev/null

# Restore uploaded avatars from the archive created alongside this dump.
STAMP="$(basename "$FILE")"
STAMP="${STAMP#wishingwall-}"
STAMP="${STAMP%.sql.gz}"
UPLOADS_FILE="$(dirname "$FILE")/wishingwall-uploads-$STAMP.tar.gz"
if [ -f "$UPLOADS_FILE" ]; then
  if ! gzip -t "$UPLOADS_FILE" 2>/dev/null; then
    echo "restore failed: $UPLOADS_FILE is not a valid gzip archive" >&2
    exit 1
  fi
  gzip -dc "$UPLOADS_FILE" | docker compose exec -T api sh -c \
    'rm -rf /app/app/static/uploads/* /app/app/static/uploads/.[!.]* /app/app/static/uploads/..?* 2>/dev/null || true; mkdir -p /app/app/static/uploads; tar -xf - -C /app/app/static/uploads'
  echo "restored uploads from $UPLOADS_FILE"
else
  echo "warning: no matching uploads archive ($UPLOADS_FILE); avatar files left unchanged" >&2
fi

# Drop existing websocket connections and let the API rebuild epoch/seq.
docker compose restart api >/dev/null

# Wait until the public entry reports a healthy backend.
i=0
while [ "$i" -lt 60 ]; do
  if curl -fsS http://localhost:"${WEB_PORT:-8088}"/api/health 2>/dev/null | grep -q '"status":"ok"'; then
    echo "restore ok: $FILE"
    exit 0
  fi
  i=$((i + 1))
  sleep 1
done
echo "restore finished but /api/health is not ok yet; check: docker compose ps" >&2
exit 1
