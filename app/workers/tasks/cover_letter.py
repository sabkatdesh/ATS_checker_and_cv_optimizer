"""Arq task: write the letter ordered for a finished CV."""

import asyncio
from functools import partial
from typing import Any

import structlog

from app.container import Container
from app.domain.cv.cover_letter import CoverLetterStructured
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.cv.rewrite import RewrittenCV
from app.pipeline.errors import PipelineCancelled, PipelineStepFailed
from app.pipeline.job_hooks import EventHooks
from app.pipeline.state import PipelineState, RunOptions
from app.ports.jobs import JobRow
from app.services.evidence import load_evidence, source_profile
from app.services.finalize import SessionFinish
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded
from app.workers.run_gate import gated
from app.workers.supervise import OnClaim, RunLost, RunScope, claim, supervised

_log = structlog.get_logger("jobs")


class LetterRunner:
    def __init__(self, c: Container, *, on_claim: OnClaim | None = None) -> None:
        self._c = c
        self._on_claim = on_claim

    async def run(self, job_id: str, enqueue_seq: int) -> None:
        job = await claim(self._c, job_id, enqueue_seq, self._on_claim)
        if job is not None:
            await supervised(self._c, job, partial(self._execute, job))

    async def _execute(self, job: JobRow, scope: RunScope) -> None:
        c = self._c
        try:
            await scope.owned(self._write_and_finish(job, scope))
        except RunLost:
            raise
        except PipelineCancelled:
            await finish_cancelled(c, job, if_seq=job.enqueue_seq)
        except PipelineStepFailed as failure:
            _log.warning("job.step_failed", job_id=job.id, step=failure.step, code=failure.code)
            await finish_failed(c, job, failure.code, if_seq=job.enqueue_seq)
        except Exception as exc:  # never the exception text: it may carry CV or JD content
            _log.error("job.failed", job_id=job.id, error_type=type(exc).__name__)
            await finish_failed(c, job, "INTERNAL", if_seq=job.enqueue_seq)

    async def _write_and_finish(self, job: JobRow, scope: RunScope) -> None:
        c = self._c
        state = await asyncio.to_thread(_state, c, job)
        if state is None:
            await finish_failed(c, job, "SESSION_ENDED", if_seq=job.enqueue_seq)
            return
        hooks = EventHooks(c, job.id)
        result = await c.pipeline.aletter(job.id, state, hooks=hooks, cancel=scope.token)
        letter: CoverLetterStructured | None = result.get("cover_letter")
        if letter is None:
            await finish_failed(c, job, "LETTER_FAILED", if_seq=job.enqueue_seq)
            return
        tone = state["options"].cover_letter_tone or "formal"
        fields = {"letter": letter, "tone": tone}
        finish = SessionFinish("succeeded", "succeeded", "rewrite_started", fields)
        await finish_succeeded(c, job, finish, if_seq=job.enqueue_seq)


def _state(c: Container, job: JobRow) -> PipelineState | None:
    """The CV as it is now (edits included) and the job post it was made for."""
    session = c.sessions.get(job.user_id, str(job.session_id))
    if session is None or session.status != "succeeded" or not session.tailored_cv:
        return None
    evidence = load_evidence(session)
    if evidence is None:
        return None
    live = dict(c.master_profiles.get_default(job.user_id) or {})
    asked = job.input or {}
    options = RunOptions(
        cover_letter=True,
        cover_letter_tone=asked.get("tone") or "formal",
        cover_letter_length=asked.get("length") or "standard",
    )
    return {
        "session_id": session.id,
        "tailored_cv": RewrittenCV.model_validate(session.tailored_cv),
        "jd": evidence.jd,
        "source_cv": profile_to_universal_cv(source_profile(session, live)).cv,
        "options": options,
    }


async def cover_letter(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    runner = LetterRunner(ctx["c"], on_claim=ctx["gate"].claimed)
    await gated(ctx, job_id, enqueue_seq, partial(runner.run, job_id, enqueue_seq))
