import logging
from collections.abc import Callable, Mapping
from functools import wraps
from typing import Any, cast

import structlog

from app.container import Container
from app.domain.credits.refund_policy import cancel_progress
from app.pipeline.errors import NotAwaitingInput, PipelineCancelled, PipelineStepFailed
from app.pipeline.state import RunOptions
from app.ports.pipeline import JsonDict
from app.services.finalize import finalize_session
from app.services.settlement import settle_session
from app.services.terminal import finish_session

logger = logging.getLogger(__name__)
_log = structlog.get_logger("pipeline")

AWAIT_ANSWERS = "await_answers"
AWAIT_COVER_LETTER = "cover_letter_options"
# cv_sessions.awaiting_kind values (E5)
QUESTIONS = "questions"
COVER_LETTER_OPTIONS = "cover_letter_options"
_TONES = ("formal", "conversational")
_LENGTHS = ("short", "standard")


def _options(c: Container, cover_letter: bool, tone: str | None, length: str | None) -> RunOptions:
    """Unknown tone/length values become None, so the run pauses to ask for them."""
    return RunOptions.model_validate(
        {
            "cover_letter": bool(cover_letter),
            "cover_letter_tone": tone if tone in _TONES else None,
            "cover_letter_length": length if length in _LENGTHS else None,
            "max_passes": c.settings.pipeline.max_passes,
        }
    )


def _tracked[**P](run: Callable[P, None]) -> Callable[P, None]:
    """Count the session as live for the whole run, so a cancel never takes it for an orphan."""

    @wraps(run)
    def tracked(*args: P.args, **kwargs: P.kwargs) -> None:
        with cast(Container, args[0]).active_runs.track(str(kwargs["thread_id"])):
            run(*args, **kwargs)

    return tracked


def _still_running(c: Container, user_id: str, thread_id: str) -> bool:
    """False when the session was cancelled or failed before this run got going."""
    session = c.sessions.get(user_id, thread_id)
    if session is not None and session.status == "running":
        return True
    _log.info("pipeline.run_skipped", session_id=thread_id)
    return False


def _failed(c: Container, user_id: str, thread_id: str) -> None:
    ours = True
    try:
        ours = finish_session(c, user_id, thread_id, status="failed", awaiting_kind=None)
    finally:  # a failure is our fault: the hold goes back even if the status write is lost
        if ours:
            settle_session(c, user_id, thread_id, "failed", "not_analysed")


def _step_failed(c: Container, user_id: str, thread_id: str, failure: PipelineStepFailed) -> None:
    """A required step failed: mark the session failed (no render, full refund)."""
    _log.warning("pipeline.failed", step=failure.step, code=failure.code)
    _failed(c, user_id, thread_id)


def _rewrite_passes(c: Container, thread_id: str) -> int:
    """Rewrites already run. Unreadable state counts as none, in the user's favour."""
    try:
        return int(c.pipeline.get_state(thread_id).get("values", {}).get("passes", 0))
    except Exception as exc:
        _log.warning("pipeline.passes_read_failed", error_type=type(exc).__name__)
        return 0


def _cancelled(c: Container, user_id: str, thread_id: str, cancelled: PipelineCancelled) -> None:
    """The user cancelled: mark the session cancelled and keep the share for the work done."""
    _log.info("pipeline.cancelled", node=cancelled.node, stage=cancelled.stage, when=cancelled.when)
    passes = _rewrite_passes(c, thread_id)  # before finish_session drops the checkpoints
    if finish_session(c, user_id, thread_id, status="cancelled", awaiting_kind=None):
        progress = cancel_progress(cancelled.node, cancelled.when, passes)
        settle_session(c, user_id, thread_id, "cancelled", progress)


def pause_of(state: JsonDict) -> tuple[str, JsonDict] | None:
    """The awaiting kind and session fields of a paused run's state; None when it finished."""
    next_nodes = state.get("next", [])
    values = state.get("values", {})
    if AWAIT_ANSWERS in next_nodes:
        eligibility = values.get("eligibility")
        return QUESTIONS, {
            "jd_domain": values.get("domain"),
            "score_breakdown": {
                "eligibility_score": eligibility.score if eligibility else None,
                "gaps": [q.text for q in values.get("questions", [])],
            },
        }
    if AWAIT_COVER_LETTER in next_nodes:
        return COVER_LETTER_OPTIONS, {}
    return None


def run_options(c: Container, options: JsonDict) -> RunOptions:
    """RunOptions from a session row's `options`."""
    return _options(
        c,
        bool(options.get("cover_letter")),
        options.get("cover_letter_tone"),
        options.get("cover_letter_length"),
    )


def _pause_status(c: Container, user_id: str, thread_id: str) -> bool:
    """Record a pause on the session row; False when the run finished."""
    pause = pause_of(c.pipeline.get_state(thread_id))
    if pause is None:
        return False
    kind, fields = pause
    c.sessions.update_if_status(
        user_id, thread_id, "running", status="awaiting_input", awaiting_kind=kind, **fields
    )
    return True


@_tracked
def run_new_session(
    c: Container,
    *,
    user_id: str,
    thread_id: str,
    profile: JsonDict,
    job_description: str,
    cover_letter: bool,
    cover_letter_tone: str | None,
    cover_letter_length: str | None,
) -> None:
    try:
        if not _still_running(c, user_id, thread_id):
            return
        result = c.pipeline.run(
            job_description=job_description,
            profile=profile,
            thread_id=thread_id,
            options=_options(c, cover_letter, cover_letter_tone, cover_letter_length),
        )
        if not _pause_status(c, user_id, thread_id):
            finalize_session(c, thread_id, result, user_id, profile=profile)

    except PipelineCancelled as cancelled:
        _cancelled(c, user_id, thread_id, cancelled)
    except PipelineStepFailed as failure:
        _step_failed(c, user_id, thread_id, failure)
    except Exception:
        logger.exception("Pipeline error for thread %s", thread_id)
        _failed(c, user_id, thread_id)


@_tracked
def resume_after_answers(
    c: Container, *, user_id: str, thread_id: str, reply: Mapping[str, Any] | str | None
) -> None:
    try:
        if not _still_running(c, user_id, thread_id):
            return
        result = c.pipeline.resume(thread_id, reply)
        if not _pause_status(c, user_id, thread_id):
            profile = c.master_profiles.get_default(user_id)
            finalize_session(c, thread_id, result, user_id, profile=profile)
    except NotAwaitingInput:
        _log.warning("pipeline.reply_not_awaited")
        _failed(c, user_id, thread_id)
    except PipelineCancelled as cancelled:
        _cancelled(c, user_id, thread_id, cancelled)
    except PipelineStepFailed as failure:
        _step_failed(c, user_id, thread_id, failure)
    except Exception:
        logger.exception("Resume error for thread %s", thread_id)
        _failed(c, user_id, thread_id)


@_tracked
def resume_after_cover_letter_options(
    c: Container, *, user_id: str, thread_id: str, tone: str, length: str
) -> None:
    try:
        if not _still_running(c, user_id, thread_id):
            return
        result = c.pipeline.resume_cover_letter(thread_id, tone, length)
        profile = c.master_profiles.get_default(user_id)
        finalize_session(c, thread_id, result, user_id, profile=profile)
    except PipelineCancelled as cancelled:
        _cancelled(c, user_id, thread_id, cancelled)
    except PipelineStepFailed as failure:
        _step_failed(c, user_id, thread_id, failure)
    except Exception:
        logger.exception("Cover letter resume error for %s", thread_id)
        _failed(c, user_id, thread_id)


def submit_resume(c: Container, user_id: str, thread_id: str, run: Callable[[], None]) -> None:
    """Schedule a resume. One that cannot be scheduled fails the session and refunds it,
    instead of leaving it running with a hold."""
    try:
        c.runner.submit(run)
    except Exception:
        try:
            _failed(c, user_id, thread_id)
        except Exception as exc:
            _log.error("generation.abandon_failed", error_type=type(exc).__name__)
        raise
