"""JobRunner: one delivery of a generation job, from the claim to its terminal state.

1. Claim (CAS on `queued` and `enqueue_seq`); a lost claim is a ghost or stale delivery: exit.
2. An attempt past `max_attempts` fails the job (full refund).
3. Mirror the session queued -> running, start the heartbeat and the cancel watcher.
4. Run the graph on this loop: a fresh run, a resume with the job's stored reply, or the
   checkpoint's continuation for a job re-claimed after its worker died.
5. Map the outcome to a finisher in `job_finish` (the jobs CAS decides who settles).
6. Always stop the heartbeat and the watcher.
"""

import asyncio
from typing import Any

import structlog

from app.container import Container
from app.domain.credits.refund_policy import cancel_progress
from app.domain.jobs.events import QuestionItem
from app.pipeline.errors import NotAwaitingInput, PipelineCancelled, PipelineStepFailed
from app.pipeline.job_hooks import EventHooks
from app.ports.jobs import JobRow
from app.ports.llm import CancelToken
from app.ports.queue import TaskName
from app.services.finalize import prepare_finish
from app.services.generation import AWAIT_ANSWERS, AWAIT_COVER_LETTER, pause_of, run_options
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded, pause
from app.workers.cancel_watch import watch_cancel
from app.workers.heartbeat import heartbeat_loop

_log = structlog.get_logger("jobs")
JsonDict = dict[str, Any]


class _CheckpointLost(Exception):  # noqa: N818 - internal signal, never leaves the runner
    """A resume delivery found no checkpoint to resume."""


class JobRunner:
    def __init__(self, c: Container, *, cooperative_cancel: bool = True) -> None:
        self._c = c
        self._cooperative = cooperative_cancel

    async def run(self, job_id: str, task: TaskName, enqueue_seq: int) -> None:
        c = self._c
        job = await asyncio.to_thread(c.jobs.claim, job_id, enqueue_seq, c.job_clock.now())
        if job is None:
            _log.info("job.claim_lost", job_id=job_id)
            return
        if job.attempt > c.settings.queue.max_attempts:
            await finish_failed(c, job, "MAX_ATTEMPTS")
            return
        if job.session_id is None or not await self._session_running(job):
            await finish_failed(c, job, "SESSION_ENDED")
            return
        token = CancelToken()
        queue = c.settings.queue
        helpers = [asyncio.create_task(heartbeat_loop(c, job.id, queue.heartbeat_s))]
        if self._cooperative:
            watch = watch_cancel(c, job.id, token, queue.cancel_watch_s, queue.cancel_db_poll_s)
            helpers.append(asyncio.create_task(watch))
        try:
            await self._execute(job, task, token)
        except asyncio.CancelledError:
            # A hard abort (enforce_cancel) or a shutdown: only a stop the user asked for is
            # confirmed here; anything else is the shutdown's or the reaper's to decide. Nothing
            # may replace the CancelledError: Arq must record an abort, not a failure.
            try:
                await asyncio.shield(self._confirm_if_cancelling(job))
            except Exception as exc:
                _log.error("job.abort_finish_failed", job_id=job.id, error_type=type(exc).__name__)
            raise
        finally:
            for helper in helpers:
                helper.cancel()
            await asyncio.gather(*helpers, return_exceptions=True)

    async def _confirm_if_cancelling(self, job: JobRow) -> None:
        current = await asyncio.to_thread(self._c.jobs.get_any, job.id)
        if current is not None and current.status == "cancelling":
            await finish_cancelled(self._c, current)

    async def _session_running(self, job: JobRow) -> bool:
        """Mirror queued -> running; a re-claimed job's session is already running."""
        c, uid, sid = self._c, job.user_id, str(job.session_id)
        await asyncio.to_thread(c.sessions.transition, uid, sid, "queued", None, "running")
        session = await asyncio.to_thread(c.sessions.get, uid, sid)
        return session is not None and session.status == "running"

    async def _execute(self, job: JobRow, task: TaskName, token: CancelToken) -> None:
        c = self._c
        try:
            result = await self._invoke(job, task, token)
            await self._conclude(job, result)
        except PipelineCancelled as stopped:
            _log.info("job.cancelled", job_id=job.id, node=stopped.node, when=stopped.when)
            passes = await self._passes(str(job.session_id))
            progress = cancel_progress(stopped.node, stopped.when, passes)
            now = c.job_clock.now()
            await asyncio.to_thread(c.jobs.set_progress, job.id, None, progress, now)
            await finish_cancelled(c, job)
        except PipelineStepFailed as failure:
            _log.warning("job.step_failed", job_id=job.id, step=failure.step, code=failure.code)
            await finish_failed(c, job, failure.code)
        except _CheckpointLost:
            _log.warning("job.checkpoint_lost", job_id=job.id, task=task)
            await finish_failed(c, job, "CHECKPOINT_LOST")
        except NotAwaitingInput:
            _log.warning("job.reply_not_awaited", job_id=job.id)
            await finish_failed(c, job, "INTERNAL")
        except Exception as exc:  # never the exception text: it may carry CV or JD content
            _log.error("job.failed", job_id=job.id, error_type=type(exc).__name__)
            await finish_failed(c, job, "INTERNAL")

    async def _invoke(self, job: JobRow, task: TaskName, token: CancelToken) -> JsonDict | None:
        """Run the graph; None when the thread is already paused and has nothing to resume."""
        c, p, sid = self._c, self._c.pipeline, str(job.session_id)
        hooks = EventHooks(c, job.id)
        reply = job.input or {}
        if await asyncio.to_thread(p.has_checkpoint, sid):
            waiting = (await asyncio.to_thread(p.get_state, sid)).get("next", [])
            if task == "resume" and AWAIT_ANSWERS in waiting:
                answers = reply.get("reply")
                return await p.aresume(sid, answers, hooks=hooks, cancel=token)
            if task == "resume_cover_letter" and AWAIT_COVER_LETTER in waiting:
                if reply.get("decline") is True:  # nobody chose in time (the reaper)
                    return await p.adecline_cover_letter(sid, hooks=hooks, cancel=token)
                tone = str(reply.get("tone") or "formal")
                length = str(reply.get("length") or "standard")
                return await p.aresume_cover_letter(sid, tone, length, hooks=hooks, cancel=token)
            if AWAIT_ANSWERS in waiting or AWAIT_COVER_LETTER in waiting:
                return None  # paused, with no reply for this pause: record the pause again
            return await p.acontinue(sid, hooks=hooks, cancel=token)
        if task != "generate":  # a resume never restarts the analysis from scratch
            raise _CheckpointLost
        session = await asyncio.to_thread(c.sessions.get, job.user_id, sid)
        if session is None:
            raise LookupError("session not found")
        profile = await self._profile(job.user_id)
        return await p.arun(
            job_description=session.jd_text or "",
            profile=profile,
            thread_id=sid,
            options=run_options(c, session.options),
            hooks=hooks,
            cancel=token,
        )

    async def _conclude(self, job: JobRow, result: JsonDict | None) -> None:
        c, sid = self._c, str(job.session_id)
        state = await asyncio.to_thread(c.pipeline.get_state, sid)
        paused = pause_of(state)
        if paused is not None:
            kind, fields = paused
            if not await pause(c, job, kind, _questions(state), fields):
                # Lost to a stop pressed as the run paused: nobody else runs the job now.
                current = await asyncio.to_thread(c.jobs.get_any, job.id)
                if current is not None and current.status == "cancelling":
                    await finish_cancelled(c, current)
            return
        values = result if result is not None else state.get("values", {})
        profile = await self._profile(job.user_id)
        finish = await asyncio.to_thread(prepare_finish, c, sid, values, job.user_id, profile)
        if finish is None:  # the session ended while the run finished
            await finish_failed(c, job, "SESSION_ENDED")
        elif finish.status == "failed":
            await finish_failed(c, job, "RENDER_FAILED", finish)
        else:  # succeeded, or ineligible (the job did its work; the analysis fee is kept)
            await finish_succeeded(c, job, finish)

    async def _profile(self, user_id: str) -> JsonDict:
        profile = await asyncio.to_thread(self._c.master_profiles.get_default, user_id)
        return dict(profile or {})

    async def _passes(self, thread_id: str) -> int:
        """Rewrites already run. Unreadable state counts as none, in the user's favour."""
        try:
            state = await asyncio.to_thread(self._c.pipeline.get_state, thread_id)
            return int(state.get("values", {}).get("passes", 0))
        except Exception as exc:
            _log.warning(
                "job.passes_read_failed", session_id=thread_id, error_type=type(exc).__name__
            )
            return 0


def _questions(state: JsonDict) -> list[QuestionItem]:
    if AWAIT_ANSWERS not in state.get("next", []):
        return []
    return [
        QuestionItem(id=q.id, text=q.text, hint=q.hint)
        for q in state.get("values", {}).get("questions", [])
    ]
