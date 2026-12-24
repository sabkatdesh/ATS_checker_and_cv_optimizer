"""Terminal sessions: keep the final pipeline summary on the row, then drop the checkpoints.

Paused sessions never come here; they keep their checkpoints so they can resume.
"""

from typing import Any

import structlog

from app.container import Container
from app.pipeline.summary import SessionSummary

_log = structlog.get_logger("pipeline")


def finish_session(
    c: Container, user_id: str, thread_id: str, *, expected: str = "running", **fields: Any
) -> bool:
    """Write the terminal row (with `pipeline_summary`) before deleting the checkpoints.
    `extra_warnings` are codes added after the run itself and join the summary's own.

    The row is written only while it is still `expected`. False means someone else ended the
    session first: nothing is changed, and settling is theirs.

    No summary (the reader failed) means the checkpoints stay for the prune sweep. The row update
    raises as before; a failed delete is only logged.
    """
    archived = True
    extra = fields.pop("extra_warnings", [])
    summary = None
    try:
        summary = c.pipeline.summary(thread_id)
    except Exception as exc:
        archived = False
        _log.warning("pipeline.summary_archive_failed", error_type=type(exc).__name__)
    if extra:
        base = summary or SessionSummary()
        summary = base.model_copy(update={"warnings": [*base.warnings, *extra]})
    if summary is not None:
        fields["pipeline_summary"] = summary.model_dump(mode="json")
    if not c.sessions.update_if_status(user_id, thread_id, expected, **fields):
        _log.info("pipeline.session_already_ended", session_id=thread_id)
        return False
    if archived:
        drop_checkpoints(c, thread_id)
    return True


def drop_checkpoints(c: Container, thread_id: str) -> bool:
    """False when the delete failed: the checkpoints are still there."""
    try:
        c.checkpointer.delete_thread(thread_id)
    except Exception as exc:
        _log.warning("pipeline.checkpoint_delete_failed", error_type=type(exc).__name__)
        return False
    return True
