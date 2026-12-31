#!/usr/bin/env bash
# CI only: back up made-up data, restore it, and prove that the refusals work.
# Needs PGHOST=localhost and a superuser in PGUSER/PGPASSWORD.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
base="postgresql://$PGUSER:$PGPASSWORD@localhost:5432"
fail() { echo "FAIL: $*" >&2; exit 1; }
expect_failure() { if "$@" >"$work/out" 2>&1; then fail "succeeded: $*"; fi; }

for db in source restore_ok restore_bad restore_full; do createdb "$db"; done

psql -d source -q -v ON_ERROR_STOP=1 -f "$here/prelude.sql" <<'SQL'
SQL
psql -d source -q -v ON_ERROR_STOP=1 <<'SQL'
create table auth.users (id uuid primary key, email text);
create table auth.identities (id uuid primary key default extensions.gen_random_uuid(),
                              user_id uuid references auth.users (id));
create schema lg;
create table lg.checkpoints (thread_id text);
create table public.profiles (user_id uuid primary key references auth.users (id));
-- Supabase projects have a trigger on auth.users that calls a function of the app.
create function public.on_new_user() returns trigger language plpgsql as 'begin return new; end';
create trigger on_new_user after insert on auth.users for each row execute function public.on_new_user();
create table public.credit_balances (user_id uuid primary key references public.profiles, balance int, held int);
create table public.credit_ledger (id bigserial primary key, user_id uuid references public.profiles,
                                   delta_balance int, delta_held int);
insert into auth.users values ('00000000-0000-4000-8000-000000000001', 'synthetic@example.com');
insert into auth.identities (user_id) values ('00000000-0000-4000-8000-000000000001');
insert into public.profiles values ('00000000-0000-4000-8000-000000000001');
insert into public.credit_balances values ('00000000-0000-4000-8000-000000000001', 100, 0);
insert into public.credit_ledger (user_id, delta_balance, delta_held)
  values ('00000000-0000-4000-8000-000000000001', 100, 0);
SQL

age-keygen -o "$work/a.key" 2>/dev/null
age-keygen -o "$work/b.key" 2>/dev/null
age-keygen -o "$work/wrong.key" 2>/dev/null
export AGE_RECIPIENTS="$(age-keygen -y "$work/a.key") $(age-keygen -y "$work/b.key")"
export BACKUP_DB_URL="$base/source" BACKUP_TARGET="$work/store"

bash "$here/backup.sh"
archive=$(ls "$work"/store/daily/*.tar.age)

bash "$here/restore.sh" "$archive" "$work/b.key" "$base/restore_ok" | grep -q "public.credit_ledger |     1" \
  || fail "restored data differs"

expect_failure bash "$here/restore.sh" "$archive" "$work/wrong.key" "$base/restore_bad"
cp "$archive" "$work/broken.age"
printf 'x' | dd of="$work/broken.age" bs=1 seek=300 conv=notrunc status=none
expect_failure bash "$here/restore.sh" "$work/broken.age" "$work/a.key" "$base/restore_bad"
expect_failure bash "$here/restore.sh" "$archive" "$work/a.key" "postgresql://u@db.example.com:5432/restore_x"
psql -d restore_full -q -c "create table t (i int)"
expect_failure bash "$here/restore.sh" "$archive" "$work/a.key" "$base/restore_full"
echo "backup test ok"
