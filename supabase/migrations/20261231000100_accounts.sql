-- Terms acceptance and data exports. Additive and safe to run twice.

alter table public.profiles
  add column if not exists terms_version text,
  add column if not exists terms_accepted_at timestamptz;

create table if not exists public.data_exports (
  id uuid primary key,
  user_id uuid not null references public.profiles (user_id) on delete cascade,
  path text not null,
  created_at timestamptz not null default now()
);
alter table public.data_exports enable row level security;
create index if not exists data_exports_user_id_idx on public.data_exports (user_id, created_at);
revoke all on public.data_exports from public, anon, authenticated;
grant select, insert, update, delete on public.data_exports to app_backend;

update storage.buckets set file_size_limit = 52428800 where id = 'exports';

create or replace function public.schema_version() returns text
  language sql immutable set search_path = ''
  as $$ select '20261231000100'::text $$;

revoke all on function public.schema_version() from public, anon, authenticated;
grant execute on function public.schema_version() to app_backend, service_role;
