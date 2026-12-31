-- The statements in a cover letter the person has confirmed as true. Additive, safe to run twice.

alter table public.cv_sessions add column if not exists letter_confirmed jsonb;

create or replace function public.schema_version() returns text
  language sql immutable set search_path = ''
  as $$ select '20261231000200'::text $$;

revoke all on function public.schema_version() from public, anon, authenticated;
grant execute on function public.schema_version() to app_backend, service_role;
