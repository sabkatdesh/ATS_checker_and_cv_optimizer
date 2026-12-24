from collections.abc import Callable, Coroutine, Mapping
from typing import Any, Literal, Protocol

TaskName = Literal[
    "generate", "resume", "resume_cover_letter", "cover_letter", "import_profile", "enforce_cancel"
]

# A worker function as Arq calls it: (ctx, job_id, enqueue_seq). ctx["job_id"] is the arq id.
TaskHandler = Callable[[dict[str, Any], str, int], Coroutine[Any, Any, object]]
Handlers = Mapping[TaskName, TaskHandler]


class QueueUnavailable(Exception):  # noqa: N818 - the name is part of the port contract
    """The queue backend cannot be reached (connection error or timeout)."""


def arq_job_id(task: TaskName, job_id: str, enqueue_seq: int) -> str:
    """Arq id for one delivery; a re-enqueue bumps the seq so it never collides with the old one."""
    if task == "enforce_cancel":
        return f"cancel:{job_id}:{enqueue_seq}"
    return f"{job_id}:{enqueue_seq}"


class JobQueue(Protocol):
    async def enqueue(
        self, task: TaskName, job_id: str, *, enqueue_seq: int, defer_s: float = 0
    ) -> str:
        """Queue a task and return its arq id. Enqueueing an id that exists is a no-op."""
        ...

    async def abort(self, arq_id: str, *, timeout_s: float = 2.0) -> bool:
        """Cancel a queued or running task. False when unknown, finished or not stopped in time."""
        ...

    async def exists(self, arq_id: str) -> bool:
        """True while the task is queued, deferred or in progress."""
        ...

    async def ping(self) -> None: ...
