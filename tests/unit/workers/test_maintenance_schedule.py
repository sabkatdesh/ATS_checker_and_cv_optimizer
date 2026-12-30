from app.workers.worker import CRON_JOBS


def test_upkeep_runs_once_a_day_at_21_utc() -> None:
    job = next(j for j in CRON_JOBS if j.name == "cron:maintenance")
    assert (job.hour, job.minute) == (21, 0)
