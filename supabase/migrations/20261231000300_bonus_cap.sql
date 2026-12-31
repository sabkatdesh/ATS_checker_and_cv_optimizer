-- A cap on new signup bonuses per day, counted in the same transaction as the grant.
-- The six-argument function stays, so the previous image keeps working after a rollback.

create or replace function public.claim_signup_bonus(
  p_user uuid, p_ip_bucket text, p_dev_bucket text,
  p_ip_max int, p_dev_max int, p_amount int, p_daily_max int)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_day date := (now() at time zone 'utc')::date;
  v_total int;
  v_outcome text;
begin
  -- Locked first by every caller of this function, so the count and the grant cannot race.
  insert into public.signup_guards (bucket, day, count)
  values ('all', v_day, 0)
  on conflict (bucket, day) do update set count = public.signup_guards.count
  returning count into v_total;

  if v_total >= p_daily_max then
    update public.profiles
    set bonus_review_at = now()
    where user_id = p_user and email_verified_at is not null
      and bonus_granted_at is null and bonus_review_at is null;
  end if;

  v_outcome := public.claim_signup_bonus(
    p_user, p_ip_bucket, p_dev_bucket, p_ip_max, p_dev_max, p_amount);

  if v_outcome = 'granted' then
    update public.signup_guards
    set count = public.signup_guards.count + 1
    where bucket = 'all' and day = v_day;
  end if;
  return v_outcome;
end;
$$;

revoke execute on function public.claim_signup_bonus(uuid, text, text, int, int, int, int)
  from public, anon, authenticated;
grant execute on function public.claim_signup_bonus(uuid, text, text, int, int, int, int)
  to app_backend, service_role;

create or replace function public.schema_version() returns text
  language sql immutable set search_path = ''
  as $$ select '20261231000300'::text $$;

revoke all on function public.schema_version() from public, anon, authenticated;
grant execute on function public.schema_version() to app_backend, service_role;
