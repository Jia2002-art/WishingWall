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

mkdir -p "$BACKUP_DIR"
TMP="$OUT.tmp"
trap 'rm -f "$TMP"' EXIT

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
mv "$TMP" "$OUT"
trap - EXIT

# Keep only the newest $KEEP archives.
COUNT=0
for f in $(ls -1t "$BACKUP_DIR"/wishingwall-*.sql.gz 2>/dev/null); do
  COUNT=$((COUNT + 1))
  if [ "$COUNT" -gt "$KEEP" ]; then
    rm -f "$f"
  fi
done

SIZE="$(du -h "$OUT" | cut -f1)"
echo "backup ok: $OUT ($SIZE, keeping newest $KEEP)"
