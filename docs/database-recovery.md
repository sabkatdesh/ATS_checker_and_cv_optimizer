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

Never run the tests under `tests/remote` against production. They refuse any project but dev.
