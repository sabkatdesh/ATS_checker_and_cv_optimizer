-- Job starts in one statement each, so a start costs one database round trip instead of one per
-- check. Both keep the rules of the statements they replace: the per-user advisory lock first,
-- then the counts, then the writes, all in the calling statement's transaction.
-- They must stay volatile (the default, written out here): each statement of a volatile function
-- takes a new snapshot, so the counts see what the lock's previous holder committed.
-- Security invoker: app_backend already has the table rights they use. Safe to re-run.

-- One jobs row from its columns as JSON. The caller passes the owner and the reservation.
create or replace function public.insert_job(p_user uuid, p_reservation uuid, p_job jsonb)
returns void
language sql
volatile
security invoker
set search_path = ''
as $$
  insert into public.jobs
    (id, session_id, user_id, kind, status, stage, attempt, enqueue_seq, event_seq,
     refund_progress, heartbeat_at, cancel_requested_at, expires_at, error_code, reservation_id,
     result, input, idempotency_key, enqueued_at, started_at, finished_at, created_at)
  select r.id, r.session_id, p_user, r.kind, r.status, r.stage, r.attempt, r.enqueue_seq,
     r.event_seq, r.refund_progress, r.heartbeat_at, r.cancel_requested_at, r.expires_at,
     r.error_code, p_reservation, r.result, r.input, r.idempotency_key, r.enqueued_at,
     r.started_at, r.finished_at, coalesce(r.created_at, now())
  from jsonb_populate_record(null::public.jobs, p_job) r;
$$;

-- Outcomes: 'started', or the limit that refused the start and then nothing was written:
-- 'concurrency', 'rate' (with the oldest job of the window) or 'daily'. A rejection by
-- credits_reserve raises, which undoes the whole call. `available` is what is left to spend.
create or replace function public.start_generation(
  p_user uuid, p_session jsonb, p_amount int, p_idem text,
  p_daily_cap int, p_day_start timestamptz,
  p_job jsonb, p_cap_statuses text[], p_concurrency_cap int,
  p_per_hour int, p_window_start timestamptz)
returns table (outcome text, reservation uuid, available int, oldest timestamptz)
language plpgsql
volatile
security invoker
set search_path = ''
as $$
declare
  v_count bigint;
  v_oldest timestamptz;
  v_reservation uuid;
  v_available int;
begin
  if p_job is not null and (p_concurrency_cap is null or p_per_hour is null) then
    raise exception 'INVALID_LIMITS' using errcode = 'P0001';
  end if;

  -- Held until the transaction ends, so two starts of one user cannot both pass the counts.
  if p_job is not null or p_daily_cap is not null then
    perform pg_advisory_xact_lock(hashtextextended(p_user::text, 0));
  end if;

  if p_job is not null then
    select count(*) into v_count from public.jobs j
    where j.user_id = p_user and j.kind = 'generate' and j.status = any(p_cap_statuses);
    if v_count >= p_concurrency_cap then
      return query select 'concurrency'::text, null::uuid, null::int, null::timestamptz;
      return;
    end if;

    select count(*), min(j.created_at) into v_count, v_oldest from public.jobs j
    where j.user_id = p_user and j.created_at >= p_window_start;
    if v_count >= p_per_hour then
      return query select 'rate'::text, null::uuid, null::int, v_oldest;
      return;
    end if;
  end if;

  if p_daily_cap is not null then
    select count(*) into v_count from public.cv_sessions s
    where s.user_id = p_user and s.created_at >= p_day_start and s.status <> 'failed';
    if v_count >= p_daily_cap then
      return query select 'daily'::text, null::uuid, null::int, null::timestamptz;
      return;
    end if;
  end if;

  insert into public.cv_sessions
    (id, user_id, status, jd_text, source_cv, options, template_id, paid_tier, price_credits)
  select r.id, p_user, r.status, r.jd_text, r.source_cv, r.options, r.template_id, r.paid_tier,
    r.price_credits
  from jsonb_populate_record(null::public.cv_sessions, p_session) r;

  v_reservation := public.credits_reserve(p_user, (p_session ->> 'id')::uuid, p_amount, p_idem);

  if p_job is not null then
    perform public.insert_job(p_user, v_reservation, p_job);
  end if;

  select b.balance - b.held into v_available
  from public.credit_balances b where b.user_id = p_user;
  return query select 'started'::text, v_reservation, v_available, null::timestamptz;
end;
$$;

-- A job with no session or hold, under the same lock and hourly limit.
create or replace function public.create_limited_job(
  p_user uuid, p_job jsonb, p_per_hour int, p_window_start timestamptz)
returns table (created boolean, oldest timestamptz)
language plpgsql
volatile
security invoker
set search_path = ''
as $$
declare
  v_count bigint;
  v_oldest timestamptz;
begin
  if p_per_hour is null then
    raise exception 'INVALID_LIMITS' using errcode = 'P0001';
  end if;
  perform pg_advisory_xact_lock(hashtextextended(p_user::text, 0));

  select count(*), min(j.created_at) into v_count, v_oldest from public.jobs j
  where j.user_id = p_user and j.created_at >= p_window_start;
  if v_count >= p_per_hour then
    return query select false, v_oldest;
    return;
  end if;

  perform public.insert_job(p_user, (p_job ->> 'reservation_id')::uuid, p_job);
  return query select true, null::timestamptz;
end;
$$;

revoke execute on function public.insert_job(uuid, uuid, jsonb) from public, anon, authenticated;
revoke execute on function public.start_generation(
  uuid, jsonb, int, text, int, timestamptz, jsonb, text[], int, int, timestamptz)
  from public, anon, authenticated;
revoke execute on function public.create_limited_job(uuid, jsonb, int, timestamptz)
  from public, anon, authenticated;
grant execute on function public.insert_job(uuid, uuid, jsonb) to app_backend, service_role;
grant execute on function public.start_generation(
  uuid, jsonb, int, text, int, timestamptz, jsonb, text[], int, int, timestamptz)
  to app_backend, service_role;
grant execute on function public.create_limited_job(uuid, jsonb, int, timestamptz)
  to app_backend, service_role;
