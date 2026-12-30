-- Read-only checks of a freshly migrated project. Every row must say ok.
-- Run it in the SQL editor. It changes nothing.

with rules(rule, passed) as (
  select 'row level security is on for every public table',
    not exists (
      select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relrowsecurity)
  union all
  select 'anon and authenticated cannot write any public table',
    not exists (
      select 1 from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        cross join (values ('anon'), ('authenticated')) as r(name)
      where n.nspname = 'public' and c.relkind in ('r', 'p', 'v')
        and has_table_privilege(r.name, c.oid, 'insert, update, delete, truncate'))
  union all
  select 'credit tables change only through the functions',
    -- service_role keeps update and delete on the ledger; the trigger below refuses them.
    not exists (
      select 1 from (values
          ('app_backend', 'public.credit_ledger', 'insert, update, delete, truncate'),
          ('app_backend', 'public.credit_balances', 'insert, update, delete, truncate'),
          ('app_backend', 'public.credit_reservations', 'insert, update, delete, truncate'),
          ('service_role', 'public.credit_ledger', 'insert, truncate'),
          ('service_role', 'public.credit_balances', 'insert, update, delete, truncate'),
          ('service_role', 'public.credit_reservations', 'insert, update, delete, truncate')
        ) as r(name, tbl, rights)
      where has_table_privilege(r.name, r.tbl, r.rights))
  union all
  select 'the ledger refuses update and delete',
    exists (
      select 1 from pg_trigger
      where tgrelid = 'public.credit_ledger'::regclass
        and tgname = 'credit_ledger_append_only' and tgenabled <> 'D')
  union all
  select 'app_backend is not a superuser and owns no table',
    exists (select 1 from pg_roles where rolname = 'app_backend' and not rolsuper)
    and not exists (
      select 1 from pg_class c join pg_roles r on r.oid = c.relowner
      where r.rolname = 'app_backend')
  union all
  select 'all four storage buckets exist and are private',
    (select count(*) from storage.buckets
     where id in ('photos', 'renders', 'imports', 'exports') and not public) = 4
    and not exists (select 1 from storage.buckets where public)
  union all
  select '12 templates are active',
    (select count(*) from public.templates where is_active) = 12
)
select rule, case when passed then 'ok' else 'FAIL' end as result from rules;
