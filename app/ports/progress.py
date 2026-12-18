from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from app.ports.repositories import JsonDict


class BusUnavailable(Exception):  # noqa: N818 - the name is part of the port contract
    """The progress bus cannot be reached (connection error or timeout)."""


@dataclass(frozen=True)
class WireEvent:
    seq: int
    type: str
    data: JsonDict


def channel(job_id: str) -> str:
    return f"job:{job_id}"


def cancel_key(job_id: str) -> str:
    return f"cancel:{job_id}"


class ProgressBus(Protocol):
    async def publish(self, job_id: str, event: WireEvent) -> None:
        """Fan an event out to live subscribers. Never raises: events are durable in Postgres."""
        ...

    def subscribe(self, job_id: str) -> AbstractAsyncContextManager[AsyncIterator[WireEvent]]:
        """Subscribed once entered. May raise BusUnavailable on entry or mid-stream."""
        ...

    async def set_cancel(self, job_id: str, ttl_s: int) -> None:
        """Raise the cancel flag. Raises BusUnavailable."""
        ...

    async def is_cancelled(self, job_id: str) -> bool:
        """Raises BusUnavailable."""
        ...

    async def ping(self) -> None: ...
