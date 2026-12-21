-- M6 job runtime: queueing sequence numbers, event sequence, refund high-water mark,
-- import-job payloads and an updated_at stamp. Additive only; safe to re-run.
-- Grants: app_backend already has select/insert/update/delete on the whole jobs table and
-- authenticated has select, so the new columns and indexes need no grant change.
alter table public.jobs
  add column if not exists enqueue_seq int not null default 0,
  add column if not exists event_seq int not null default 0,
  add column if not exists enqueued_at timestamptz,
  add column if not exists refund_progress text not null default 'not_analysed'
    check (refund_progress in ('not_analysed', 'analysed', 'rewrite_started')),
  add column if not exists input jsonb,
  add column if not exists result jsonb,
  add column if not exists updated_at timestamptz not null default now();

-- Profile-import jobs have no session; every other kind still needs one.
alter table public.jobs alter column session_id drop not null;
do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.jobs'::regclass and conname = 'jobs_session_required_check'
  ) then
    alter table public.jobs add constraint jobs_session_required_check
      check ((kind = 'import_profile') or session_id is not null);
  end if;
end
$$;

-- At most one generate job per session (a re-enqueue reuses the row).
create unique index if not exists jobs_one_generate_per_session
  on public.jobs (session_id) where kind = 'generate';
-- The reaper finds paused jobs whose answer window has passed.
create index if not exists jobs_awaiting_expiry_idx
  on public.jobs (expires_at) where status = 'awaiting_input';

-- What the reaper scans every minute. Old progress events are pruned by age.
create index if not exists job_events_created_idx on public.job_events (created_at);
-- Ended jobs in a time window: unsettled holds, split sessions, old results, checkpoints.
create index if not exists jobs_finished_idx
  on public.jobs (finished_at) where finished_at is not null;
-- Open holds are few among all reservations ever made.
create index if not exists credit_reservations_held_idx
  on public.credit_reservations (created_at) where status = 'held';
