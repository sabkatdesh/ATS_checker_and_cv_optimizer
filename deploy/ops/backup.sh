#!/usr/bin/env bash
# Nightly encrypted backup. Exits non-zero, and tells Sentry, when anything is wrong.
#
#   BACKUP_DB_URL    read-only connection to the database
#   AGE_RECIPIENTS   two age public keys, separated by a space
#   BACKUP_TARGET    rclone path, e.g. r2:cvo-backups
#   HEALTH_URL       the API's /health/deep (keeps the free database awake)
#   SENTRY_CRON_URL  cron monitor check-in URL (optional)
#   STORAGE_SOURCE   rclone path of the file storage, copied on Sundays (optional)
set -euo pipefail

: "${BACKUP_DB_URL:?}" "${AGE_RECIPIENTS:?}" "${BACKUP_TARGET:?}"
work=$(mktemp -d)

report() {
  [ -z "${SENTRY_CRON_URL:-}" ] || curl -fsS -m 10 "${SENTRY_CRON_URL}?status=$1" >/dev/null || true
}
finish() {
  code=$?
  rm -rf "$work"
  [ "$code" = 0 ] && report ok || report error
  exit "$code"
}
trap finish EXIT

recipients=()
for key in $AGE_RECIPIENTS; do recipients+=(-r "$key"); done
[ "${#recipients[@]}" -ge 4 ] || { echo "two age recipients are required" >&2; exit 1; }

today=$(date -u +%Y%m%d)
name="cv-$today.tar.age"

# A failed health call is reported by the uptime monitor; it must not stop the backup.
[ -z "${HEALTH_URL:-}" ] || curl -fsS -m 30 "$HEALTH_URL" >/dev/null || echo "health check failed" >&2

mkdir "$work/plain"
pg_dump "$BACKUP_DB_URL" -Fc --no-owner -t auth.users -t auth.identities -f "$work/plain/auth.dump"
pg_dump "$BACKUP_DB_URL" -Fc --no-owner -n public -n lg -f "$work/plain/app.dump"
pg_restore -l "$work/plain/app.dump" | grep -q "TABLE DATA public" \
  || { echo "the dump holds no data" >&2; exit 1; }

(cd "$work/plain" && sha256sum auth.dump app.dump >manifest.sha256)
tar -C "$work/plain" -cf - auth.dump app.dump manifest.sha256 | age "${recipients[@]}" -o "$work/$name"

previous=$(rclone lsf --files-only --format sp "$BACKUP_TARGET/daily" 2>/dev/null \
  | grep -v ";$name\$" | sort -t';' -k2 | tail -1 | cut -d';' -f1 || true)

rclone copyto "$work/$name" "$BACKUP_TARGET/daily/$name"
rclone copyto "$BACKUP_TARGET/daily/$name" "$work/check"
[ "$(sha256sum <"$work/$name")" = "$(sha256sum <"$work/check")" ] \
  || { echo "the uploaded copy differs" >&2; exit 1; }

if [ "$(date -u +%u)" = 7 ]; then
  rclone copyto "$work/$name" "$BACKUP_TARGET/weekly/$name"
  if [ -n "${STORAGE_SOURCE:-}" ]; then
    for bucket in photos renders; do
      rclone copy "$STORAGE_SOURCE$bucket" "$work/files/$bucket"
    done
    mkdir -p "$work/files"
    tar -C "$work/files" -cf - . | age "${recipients[@]}" -o "$work/files.tar.age"
    rclone copyto "$work/files.tar.age" "$BACKUP_TARGET/storage/files-$today.tar.age"
  fi
fi

size=$(stat -c %s "$work/$name")
echo "backup $name: $size bytes"
if [ -n "$previous" ] && [ "$size" -lt $((previous / 2)) ]; then
  echo "less than half the size of the previous backup" >&2
  exit 1
fi
