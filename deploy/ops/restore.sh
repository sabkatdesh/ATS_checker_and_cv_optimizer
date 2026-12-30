#!/usr/bin/env bash
# Restores one encrypted backup into an empty scratch database on this machine.
#   restore.sh <backup.tar.age> <age-identity-file> postgresql://user@localhost:5432/restore_name
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
refuse() { echo "refused: $1" >&2; exit 2; }

[ $# -eq 3 ] || { echo "usage: restore.sh <backup> <identity> <database url>" >&2; exit 2; }
archive=$1 identity=$2 url=$3

# The URL is checked as text, before any tool reads it. No query string: it can override the host.
[[ $url != *\?* ]] || refuse "the URL must have no query string"
[[ $url =~ ^postgres(ql)?://([^/@]*@)?(localhost|127\.0\.0\.1)(:[0-9]+)?/(restore_[A-Za-z0-9_]+)$ ]] \
  || refuse "only localhost and a database named restore_..."
[ -f "$archive" ] || { echo "no such backup" >&2; exit 1; }
[ -f "$identity" ] || { echo "no such identity file" >&2; exit 1; }

sql() { psql "$url" -X -q -v ON_ERROR_STOP=1 "$@"; }

tables=$(sql -At -c "select count(*) from pg_tables where schemaname not in ('pg_catalog','information_schema')")
[ "$tables" = 0 ] || refuse "the database is not empty"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
age -d -i "$identity" "$archive" | tar -x -C "$work"
(cd "$work" && sha256sum -c --quiet manifest.sha256)

sql -f "$here/prelude.sql"
# No grants: they name Supabase roles a scratch database lacks. A real recovery gets its grants
# from the migrations (docs/database-recovery.md).
restore() { pg_restore --no-owner --no-privileges --exit-on-error -d "$url" "$@"; }
restore --section=pre-data "$work/auth.dump"
restore --section=data "$work/auth.dump"
# The app's foreign keys need the auth primary keys. Triggers on auth tables need the app's
# functions, so they come last.
pg_restore -l "$work/auth.dump" >"$work/auth.list"
grep -v ' TRIGGER ' "$work/auth.list" >"$work/auth.keys"
restore --section=post-data -L "$work/auth.keys" "$work/auth.dump"
# The scratch database already has a public schema.
pg_restore -l "$work/app.dump" | grep -v ' SCHEMA - public ' >"$work/app.list"
restore -L "$work/app.list" "$work/app.dump"
if grep ' TRIGGER ' "$work/auth.list" >"$work/auth.triggers"; then
  restore -L "$work/auth.triggers" "$work/auth.dump"
fi

echo "restored; checking"
sql -f "$here/checks.sql"
