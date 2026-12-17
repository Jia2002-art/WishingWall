#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

# Logical MySQL backup (single transaction, gzip) with retention.
# Usage: scripts/backup.sh
# Env: BACKUP_DIR (default ./backups), BACKUP_KEEP (default 7)
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP="${BACKUP_KEEP:-7}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUP_DIR/wishingwall-$STAMP.sql.gz"
UPLOADS_OUT="$BACKUP_DIR/wishingwall-uploads-$STAMP.tar.gz"

mkdir -p "$BACKUP_DIR"
TMP="$OUT.tmp"
UPLOADS_TMP="$UPLOADS_OUT.tmp"
trap 'rm -f "$TMP" "$UPLOADS_TMP"' EXIT

docker compose exec -T mysql sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysqldump -uroot --single-transaction --quick --routines --triggers --hex-blob --default-character-set=utf8mb4 --set-gtid-purged=OFF "$MYSQL_DATABASE"' \
  | gzip -9 > "$TMP"

# Sanity check: the dump must not be empty or truncated mid-stream.
if ! gzip -t "$TMP" 2>/dev/null; then
  echo "backup failed: gzip stream is invalid" >&2
  exit 1
fi
if ! gzip -dc "$TMP" | tail -n 5 | grep -q "Dump completed"; then
  echo "backup failed: dump did not finish cleanly" >&2
  exit 1
fi
# Uploaded avatars live on the api volume; archive them alongside the dump.
docker compose exec -T api sh -c \
  'mkdir -p /app/app/static/uploads && tar -czf - -C /app/app/static/uploads .' \
  > "$UPLOADS_TMP"
if ! gzip -t "$UPLOADS_TMP" 2>/dev/null; then
  echo "backup failed: uploads archive is invalid" >&2
  exit 1
fi

mv "$TMP" "$OUT"
mv "$UPLOADS_TMP" "$UPLOADS_OUT"
trap - EXIT

# Keep only the newest $KEEP archives of each kind.
prune() {
  COUNT=0
  for f in $(ls -1t "$BACKUP_DIR"/$1 2>/dev/null); do
    COUNT=$((COUNT + 1))
    if [ "$COUNT" -gt "$KEEP" ]; then
      rm -f "$f"
    fi
  done
}
prune 'wishingwall-*.sql.gz'
prune 'wishingwall-uploads-*.tar.gz'

SIZE="$(du -h "$OUT" | cut -f1)"
UPLOADS_SIZE="$(du -h "$UPLOADS_OUT" | cut -f1)"
echo "backup ok: $OUT ($SIZE) + $UPLOADS_OUT ($UPLOADS_SIZE, keeping newest $KEEP)"
