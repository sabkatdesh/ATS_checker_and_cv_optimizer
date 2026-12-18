import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, suppress

import structlog
from pydantic import SecretStr

from app.adapters.redis_common import REDIS_DOWN, build_client
from app.ports.progress import BusUnavailable, WireEvent, cancel_key, channel

_POLL_S = 1.0  # get_message poll slice; keeps the loop cancellable under a socket timeout


def _decode(raw: bytes | str) -> WireEvent | None:
    try:
        obj = json.loads(raw)
        return WireEvent(seq=int(obj["seq"]), type=str(obj["type"]), data=dict(obj["data"]))
    except (ValueError, KeyError, TypeError):
        return None  # a malformed message is dropped; the durable replay has the real event


class RedisBus:
    """ProgressBus on Redis pub/sub (channel job:{id}) plus a TTL flag (key cancel:{id})."""

    def __init__(self, url: SecretStr, *, socket_timeout_s: float = 2.0) -> None:
        self._redis = build_client(url, socket_timeout_s)

    async def aclose(self) -> None:
        with suppress(*REDIS_DOWN):
            await self._redis.aclose()

    async def publish(self, job_id: str, event: WireEvent) -> None:
        payload = json.dumps({"seq": event.seq, "type": event.type, "data": event.data})
        try:
            await self._redis.publish(channel(job_id), payload)
        except REDIS_DOWN as exc:
            # Never the exception text or URL; the event is durable in Postgres anyway.
            structlog.get_logger("progress").warning(
                "progress_publish_failed", job_id=job_id, error_type=type(exc).__name__
            )

    @asynccontextmanager
    async def subscribe(self, job_id: str) -> AsyncIterator[AsyncIterator[WireEvent]]:
        pubsub = self._redis.pubsub(ignore_subscribe_messages=True)
        try:
            await pubsub.subscribe(channel(job_id))
        except REDIS_DOWN as exc:
            with suppress(*REDIS_DOWN):
                await pubsub.aclose()
            raise BusUnavailable(type(exc).__name__) from None

        async def events() -> AsyncGenerator[WireEvent]:
            while True:
                try:
                    msg = await pubsub.get_message(timeout=_POLL_S)
                except REDIS_DOWN as exc:
                    raise BusUnavailable(type(exc).__name__) from None
                if msg is None or msg.get("type") != "message":
                    continue
                event = _decode(msg["data"])
                if event is not None:
                    yield event

        it = events()
        try:
            yield it
        finally:
            await it.aclose()
            with suppress(*REDIS_DOWN):
                await pubsub.unsubscribe(channel(job_id))
            with suppress(*REDIS_DOWN):
                await pubsub.aclose()

    async def set_cancel(self, job_id: str, ttl_s: int) -> None:
        try:
            await self._redis.set(cancel_key(job_id), "1", ex=ttl_s)
        except REDIS_DOWN as exc:
            raise BusUnavailable(type(exc).__name__) from None

    async def is_cancelled(self, job_id: str) -> bool:
        try:
            return bool(await self._redis.exists(cancel_key(job_id)))
        except REDIS_DOWN as exc:
            raise BusUnavailable(type(exc).__name__) from None

    async def ping(self) -> None:
        try:
            await self._redis.ping()
        except REDIS_DOWN as exc:
            raise BusUnavailable(type(exc).__name__) from None
