# Operations

For the person who runs CV Optimizer. Deploying and rolling back are in `deployment.md`, the
database in `database-recovery.md`, sign-in and email in `auth-setup.md`.

## Where to look

| Question | Place |
|---|---|
| Is it up? | `https://api.<domain>/health/deep`: database, schema, Redis, worker, release |
| What did it cost, why are starts paused? | `https://<domain>/admin` (owner account only) |
| What broke? | Sentry (errors and the backup monitor), Railway logs |
| What did one model call do? | Langfuse: step, tokens, cost, latency. It never holds CV text |

## Owner tasks

**Read costs.** Open `/admin`: the last 30 days by step and by day, and the cost per CV. Compare
it with the AWS bill once a week; they should agree within 10%.

**Pause new generations.** `/admin`, "Pause new CVs". Running ones finish and nobody is charged
for a refused start. "Resume new CVs" turns it back on.

**Approve held bonuses.** `/admin`, "Held bonuses". A bonus is held when one address or device
asked for several, or more than 50 were granted that day. Approving twice grants once.

**Make an account the owner.** In the Supabase SQL editor:

```sql
update auth.users set raw_app_meta_data = raw_app_meta_data || '{"role": "admin"}'
where email = '<your address>';
```

Sign out and in again.

**Turn the captcha off during a Turnstile outage.** Supabase dashboard, Authentication, Attack
Protection: switch CAPTCHA off. Switch it on again afterwards. The frontend needs no change.

**Reopen after a free-tier pause.** Supabase dashboard, the project, "Restore". The app recovers
without a restart; check `/health/deep`.

## Rotate a key

Always in this order: create the new key, set it, deploy (or restart the service), check, then
revoke the old one.

| Key | Set in | Check |
|---|---|---|
| AWS access key of `cvo-prod-bedrock` | Railway `worker` | make one CV |
| `SUPABASE_SECRET_KEY` | Railway `api`, `worker` | download a CV |
| `app_backend` password (`DB__DSN`) | Supabase SQL, then Railway | `/health/ready` |
| Redis password | Railway `redis`, then `REDIS__URL` | `/health/deep` |
| Resend key | Supabase SMTP settings | sign up a test address |
| Railway and Cloudflare tokens | GitHub environments | run the `deploy` workflow |
| R2 and storage keys | Railway `cron` | run the cron once |

Changing `BONUS__HASH_PEPPER` resets the signup limits per device. Change it only if it leaked.

## Backups

A `cron` service writes an encrypted dump to R2 every night, keeps daily copies 14 days and
weekly ones 56, and reports to Sentry. It needs two age private keys, held by the owner in two
places: **without one of them a backup cannot be read**.

Restore drill, on your own machine with Postgres 17 and pgvector:

```bash
rclone copyto r2:cvo-backups/daily/cv-<date>.tar.age backup.tar.age
createdb restore_<date>
deploy/ops/restore.sh backup.tar.age <key file> postgresql://localhost/restore_<date>
psql postgresql://localhost/restore_<date> -f deploy/ops/checks.sql
```

`restore.sh` refuses anything but an empty `restore_*` database on this machine. Delete the
decrypted files and the database afterwards.

## When something is wrong

None of these has been rehearsed yet; write the date next to each one when it has been.

| Sign | Likely cause | Do | Tested |
|---|---|---|---|
| "New CVs are paused", `daily_spend` | the $3 day limit | wait until midnight in Dhaka, or raise `OPS__DAILY_LLM_USD` | not yet |
| Alert `llm.auth_denied` | AWS key revoked or a budget action | check IAM and the budget; starts resume 10 minutes after the last refusal | not yet |
| `/health/deep`: `worker` down | worker crashed or out of memory | Railway logs, restart; stuck jobs resume or refund | not yet |
| `/health/deep`: `redis` down | Redis restarted | restart it; waiting jobs come back | not yet |
| `/health/deep`: `schema: behind` | a deploy before its migration | push the migration, or roll back | not yet |
| `/health/deep`: database down | project paused, or connections used up | restore the project; check pool sizes | not yet |
| Backup alert | dump, upload or size check failed | read the `cron` log, run it again | not yet |
| Ledger alert | balances differ from the ledger | pause generation, run `scripts/check_ledger.py`, do not edit by hand | not yet |
| People get no email | Resend limit or DNS | Resend dashboard, SPF and DKIM | not yet |

## Drills (staging, fake model)

| Drill | Pass when |
|---|---|
| `scripts/drill_load.py` with 20 users | every start answered, p95 under 1 s, one job for a double click |
| Restart the worker during a run | the CV finishes, one charge |
| Lower the worker's memory until it dies | the job resumes, or a full refund |
| Restart Redis, then clear it | starts answer 503 without holding credits |
| Deploy during a run | the run finishes, the browser reconnects |
| A 16-minute progress stream | no missing or repeated events |
| Pause the dev project | `/health/deep` turns red, an alert arrives, recovery without restart |
| Make the backup fail | an alert arrives |
| Roll back | the previous commit serves within 5 minutes |

After each: `scripts/check_ledger.py` shows no difference and no stuck hold.

## Monthly bill (estimate, not yet measured)

| Item | Estimate |
|---|---|
| Railway production | $13 to $15 |
| Railway staging, on demand | under $3 |
| Supabase, Cloudflare, Resend, Sentry, Langfuse | $0 on free plans |
| Domain | about $1 |
| Bedrock | about $0.15 per CV, limit $30 |

Move to Supabase Pro ($25 a month) when the database passes 350 MB, storage passes 700 MB, or
there are users whose data you cannot afford to lose.
