# Deployment

GitHub Actions builds one server image per commit on `main` and publishes it to GHCR. Railway runs
it as `api` and `worker`, next to a private `redis` and, in production, a `cron` service for
backups. Cloudflare Pages serves the frontend.

The Railway project is described in `.railway/railway.ts`, with the values in
`.railway/values.ts`.

## Once, by the owner

### Railway
1. Create the project `cv-optimizer` with the environments `staging` and `production`.
2. Create one **project token** per environment.
3. Set a custom usage alert at $15. Do not set a compute hard limit: it takes the app offline.
4. After the first apply, enter every variable that the configuration keeps (`preserve()`) in the
   dashboard. `REDIS__URL` is
   `redis://default:${{redis.REDIS_PASSWORD}}@${{redis.RAILWAY_PRIVATE_DOMAIN}}:6379/0`.
5. Set what the configuration file cannot: the `cron` service's schedule `0 20 * * *` (02:00 in
   Dhaka) with restart "never"; memory limits of 768 MB for `api`, 1.5 GB for `worker`.

### Backups
1. In the Supabase SQL editor, create the role the nightly backup reads with:

```sql
create role backup_reader login bypassrls password '<a long random one>';
grant usage on schema public, lg, auth to backup_reader;
grant select on all tables in schema public, lg to backup_reader;
grant select on all sequences in schema public, lg to backup_reader;
grant select on auth.users, auth.identities to backup_reader;
alter default privileges in schema public, lg grant select on tables to backup_reader;
alter default privileges in schema public, lg grant select on sequences to backup_reader;
```

   If Supabase refuses `bypassrls` or a grant on `auth`, use the `postgres` user in
   `BACKUP_DB_URL` and accept that the backup job can then write too.
2. On the `cvo-backups` R2 bucket add lifecycle rules: delete `daily/` after 14 days, `weekly/`
   and `storage/` after 56 days. The privacy page promises this; the backup job never deletes.

### GitHub
1. Environments `staging` and `production`. `production` accepts only `main` and needs a review.
2. Protect `main`: a pull request with green checks.
3. Make the two GHCR packages public.

| Kind | Name | Note |
|---|---|---|
| Secret | `RAILWAY_TOKEN` | the environment's project token |
| Secret | `CLOUDFLARE_API_TOKEN` | Pages edit only |
| Secret | `SMOKE_USER_PASSWORD` | staging only |
| Variable | `APP_ORIGIN`, `API_DOMAIN` | for example `https://<domain>`, `api.<domain>` |
| Variable | `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | public |
| Variable | `TURNSTILE_SITE_KEY`, `SENTRY_FRONTEND_DSN`, `AUTH_GOOGLE` | public |
| Variable | `LEGAL_OPERATOR`, `LEGAL_EMAIL` | shown on the legal pages |
| Variable | `CLOUDFLARE_ACCOUNT_ID`, `PAGES_PROJECT` | |
| Variable | `SMOKE_USER_EMAIL` | staging only; the user needs a profile, accepted terms and credits |

### Cloudflare
- DNS for `api.<domain>` is **DNS only**. Behind the proxy every person would share one address,
  and one rate limit.

## Day to day

| Action | How |
|---|---|
| Deploy | Run the `deploy` workflow with a commit on `main`, approve production |
| Roll back the server | Run the same workflow with an older commit |
| Roll back the frontend | Cloudflare Pages, "Rollback to this deployment" |
| Start or stop staging | The `staging` workflow, `up` or `down` |
| Roll back the database | Never. Fix forward, see `database-recovery.md` |

Database migrations are pushed **before** the deploy that needs them.

## Not yet verified

These were written from the providers' documentation and have not run against a real project:
the workflows, the plan and apply of the configuration, and starting staging again with
`railway redeploy` after `railway down`. Rehearse them on staging before production, and read the
first plan line by line. After the first deploy, call the API more than 30 times a minute with a
made-up `X-Real-IP` and `X-Forwarded-For`: it must still answer 429.
