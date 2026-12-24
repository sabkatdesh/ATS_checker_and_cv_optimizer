"""Job refusals: start limits (raised inside the start transaction) and job-state conflicts.

The API maps each one to its problem+json code."""


class ConcurrencyLimited(Exception):  # noqa: N818 - the name is part of the start contract
    """The user already has `limit` queued, running or cancelling generations."""

    def __init__(self, limit: int, retry_after_s: int) -> None:
        super().__init__("concurrency limit reached")
        self.limit = limit
        self.retry_after_s = retry_after_s


class CreationRateLimited(Exception):  # noqa: N818 - the name is part of the start contract
    """The user created `limit` jobs in the last hour; the oldest leaves the window then."""

    def __init__(self, limit: int, retry_after_s: int) -> None:
        super().__init__("job creation rate limit reached")
        self.limit = limit
        self.retry_after_s = retry_after_s


class LetterInProgress(Exception):  # noqa: N818 - maps to LETTER_IN_PROGRESS
    """A letter for this session is already queued, running or stopping."""


class JobNotFound(Exception):  # noqa: N818 - maps to JOB_NOT_FOUND
    """No such job for this user (another user's job is not found either, never forbidden)."""


class JobNotCancellable(Exception):  # noqa: N818 - maps to JOB_NOT_CANCELLABLE
    """The job has already ended."""


class SessionNotAwaitingInput(Exception):  # noqa: N818 - maps to SESSION_NOT_AWAITING_INPUT
    """The answers came after the session was cancelled, ended or expired."""
