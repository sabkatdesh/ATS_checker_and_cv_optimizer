-- Beta operations: a readable schema version, richer cost records and the generation switch.
-- Additive and safe to run twice.

create or replace function public.schema_version() returns text
  language sql immutable set search_path = ''
  as $$ select '20261231000000'::text $$;

revoke all on function public.schema_version() from public, anon, authenticated;
grant execute on function public.schema_version() to app_backend, service_role;

alter table public.llm_calls
  add column if not exists attempts int,
  add column if not exists repaired boolean,
  add column if not exists fallback_used boolean;

create index if not exists llm_calls_created_at_idx on public.llm_calls (created_at);

-- The app may not read the storage schema, only the total size of the files.
create or replace function public.storage_bytes() returns bigint
  language sql stable security definer set search_path = ''
  as $$ select coalesce(sum((metadata ->> 'size')::bigint), 0)::bigint from storage.objects $$;

revoke all on function public.storage_bytes() from public, anon, authenticated;
grant execute on function public.storage_bytes() to app_backend;

insert into public.feature_flags (key, enabled)
values ('generation', true)
on conflict (key) do nothing;
