# Database recovery

Migrations are additive and are applied before the code that needs them, so the previous image
keeps working after a rollback. The database itself is never rolled back.

## After every migration push

Run `supabase/checks/production.sql` in the SQL editor. Every row must say `ok`.

The check is read-only. To see that it can fail, try it on the dev project inside a transaction
that is rolled back:

```sql
begin;
alter table public.templates disable row level security;
-- paste supabase/checks/production.sql here; one row must say FAIL
rollback;
```

## When something goes wrong

| Situation | Action |
|---|---|
| A push stops partway, no users yet | Read which files were applied. Fix forward, or delete and recreate the empty project |
| A push stops partway, with users | Keep the old image running. Take a backup. Fix with a new migration |
| A migration damaged data | Pause generation on `/admin`, restore the last backup into a **new** project, then switch the settings to it |

## Restore into a new project

Not rehearsed. Try it once on a throwaway project before you rely on it.

`restore.sh` is for checking a backup on your own machine; it refuses a remote database. For a
real recovery the tables, grants and policies come from the migrations, and only the data from
the backup:

```bash
work=$(mktemp -d)
age -d -i <key file> backup.tar.age | tar -x -C "$work"
npx supabase@2.122.1 db push --db-url "$NEW_DB_URL"
psql "$NEW_DB_URL" -c "truncate public.templates, public.feature_flags cascade"
for dump in auth app; do
  PGOPTIONS='-c session_replication_role=replica' \
    pg_restore --data-only --no-owner --no-privileges --exit-on-error \
    -d "$NEW_DB_URL" "$work/$dump.dump"
done
psql "$NEW_DB_URL" -f deploy/ops/checks.sql
rm -rf "$work"
```

`replica` mode stops the sign-up triggers from creating profiles a second time. Then copy the
newest `storage/` archive back into the buckets, set the new project's values in Railway and
GitHub, and deploy. Everyone has to sign in again.

Never run the tests under `tests/remote` against production. They refuse any project but dev.
