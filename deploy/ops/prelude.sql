-- What a Supabase project provides and the dumps rely on, for a scratch database only.
do $$
declare r text;
begin
  foreach r in array array['anon', 'authenticated', 'service_role', 'app_backend',
                           'supabase_auth_admin', 'supabase_admin',
                           'postgres', 'backup_reader'] loop
    if not exists (select 1 from pg_roles where rolname = r) then
      execute format('create role %I nologin', r);
    end if;
  end loop;
end $$;

create schema if not exists auth;
create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists pg_trgm with schema extensions;
create extension if not exists vector with schema extensions;

create or replace function auth.uid() returns uuid language sql stable
  as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
