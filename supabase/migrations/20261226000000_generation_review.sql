-- What a finished run keeps so its CV can be reviewed, re-scored and re-checked later.
-- Additive and safe to run twice. evidence holds the structured job post and the person's
-- own answers: same owner, row level security and cascade delete as the CV itself.

alter table public.cv_sessions
  add column if not exists ai_cv jsonb,
  add column if not exists evidence jsonb,
  add column if not exists review_rev int not null default 0,
  add column if not exists open_claims int not null default 0,
  add column if not exists undelivered_credits int not null default 0;

create unique index if not exists jobs_one_active_letter_per_session
  on public.jobs (session_id)
  where kind = 'cover_letter' and status in ('queued', 'running', 'cancelling');
