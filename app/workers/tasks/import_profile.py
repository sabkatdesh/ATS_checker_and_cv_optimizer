"""Arq task: read a pasted CV (`jobs.input`) into a structured profile (`jobs.result`)."""

from functools import partial
from typing import Any

import structlog

from app.container import Container
from app.ports.jobs import JobRow
from app.ports.llm_errors import LLMCancelled
from app.services import profile_import
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded
from app.workers.run_gate import gated
from app.workers.supervise import OnClaim, RunLost, RunScope, claim, supervised

_log = structlog.get_logger("jobs")


async def import_profile(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    run = partial(_run, ctx["c"], job_id, enqueue_seq, ctx["gate"].claimed)
    await gated(ctx, job_id, enqueue_seq, run)


async def _run(
    c: Container, job_id: str, enqueue_seq: int, on_claim: OnClaim | None = None
) -> None:
    job = await claim(c, job_id, enqueue_seq, on_claim)
    if job is not None:
        await supervised(c, job, partial(_import, c, job))


async def _import(c: Container, job: JobRow, scope: RunScope) -> None:
    try:
        cv_text = (job.input or {})["cv_text"]
        read = profile_import.import_profile(
            c.llm, c.prompts, cv_text, cancel=scope.token, user_id=job.user_id
        )
        profile = await scope.owned(read)
        result = profile.model_dump(mode="json")
        await finish_succeeded(c, job, result=result, if_seq=job.enqueue_seq)
    except RunLost:  # logged by `supervised`; whoever has the job now ends it
        raise
    except LLMCancelled:
        _log.info("job.cancelled", job_id=job.id)
        await finish_cancelled(c, job, if_seq=job.enqueue_seq)
    except profile_import.ProfileImportFailed as failure:
        await finish_failed(c, job, failure.code, if_seq=job.enqueue_seq)
    except Exception as exc:  # never the exception text: it may carry CV content
        _log.error("job.failed", job_id=job.id, error_type=type(exc).__name__)
        await finish_failed(c, job, "INTERNAL", if_seq=job.enqueue_seq)
