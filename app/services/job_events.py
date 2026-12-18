import asyncio
from typing import Protocol

import structlog
from pydantic import BaseModel

from app.domain.jobs.events import EVENT_MODELS
from app.ports.jobs import JobEventsRepo
from app.ports.progress import ProgressBus, WireEvent

log = structlog.get_logger("job_events")


class EventContext(Protocol):
    """Whatever carries the two collaborators emit needs (the Container satisfies it)."""

    @property
    def job_events(self) -> JobEventsRepo: ...

    @property
    def bus(self) -> ProgressBus: ...


async def emit(c: EventContext, job_id: str, type: str, data: BaseModel) -> int:
    """Persist the event, then fan it out. A DB failure raises; a publish failure only logs."""
    model = EVENT_MODELS.get(type)
    if model is None:
        raise ValueError(f"unknown event type: {type}")
    if not isinstance(data, model):
        raise ValueError(f"event type {type} needs {model.__name__}, got {data.__class__.__name__}")
    payload = data.model_dump(mode="json")
    seq = await asyncio.to_thread(c.job_events.append, job_id, type, payload)
    try:
        await c.bus.publish(job_id, WireEvent(seq, type, payload))
    except Exception:
        log.warning("job_event_publish_failed", job_id=job_id, type=type, seq=seq)
    return seq
